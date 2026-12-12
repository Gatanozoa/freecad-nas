"""Publish the approved Sculta references. Reject unknown or occupied tags."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

RELEASE = {
    "gateway": ("sculta-agent-gateway", "2.0.0"),
    "worker": ("sculta-agent-worker", "2.0.0"),
    "mobile": ("sculta-mobile", "0.11.0-ios.1"),
}
ACCEPT = ", ".join((
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


http = urllib.request.build_opener(NoRedirect)


def manifest(name, ref, password=None):
    scope = "pull,push" if password else "pull"
    query = urllib.parse.urlencode({
        "service": "ghcr.io", "scope": f"repository:{name}:{scope}"
    })
    request = urllib.request.Request("https://ghcr.io/token?" + query)
    if password:
        credentials = f"{os.environ['GITHUB_ACTOR']}:{password}".encode()
        request.add_header("Authorization", "Basic " + base64.b64encode(credentials).decode())
    with http.open(request, timeout=30) as response:
        bearer = json.load(response)["token"]
    request = urllib.request.Request(
        f"https://ghcr.io/v2/{name}/manifests/{ref}",
        headers={"Authorization": "Bearer " + bearer, "Accept": ACCEPT},
    )
    try:
        with http.open(request, timeout=30) as response:
            data = response.read()
            digest = "sha256:" + hashlib.sha256(data).hexdigest()
            if response.headers.get("Docker-Content-Digest") != digest:
                raise RuntimeError("Registry digest mismatch")
            return digest, json.loads(data)
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        errors = json.load(exc).get("errors", [])
        if not errors or any(e.get("code") not in {"MANIFEST_UNKNOWN", "NAME_UNKNOWN"} for e in errors):
            raise
        return None


def docker(*args, **options):
    return subprocess.run(["docker", *args], check=True, text=True, **options)


def inspect(ref):
    result = docker("image", "inspect", ref, capture_output=True)
    image = json.loads(result.stdout)[0]
    if (image["Os"], image["Architecture"]) != ("linux", "amd64"):
        raise RuntimeError(f"Unexpected platform for {ref}")
    return image


def verify(name, tag, password, expected, published_digest):
    ref = f"ghcr.io/{name}:{tag}"
    digest, metadata = manifest(name, tag, password)
    if digest != published_digest or digest != manifest(name, digest, password)[0]:
        raise RuntimeError(f"Tag or manifest changed during publication: {ref}")
    if "manifests" in metadata:
        linux = [x for x in metadata["manifests"]
                 if x.get("platform", {}).get("architecture") == "amd64"
                 and x["platform"].get("os") == "linux"]
        if len(linux) != 1:
            raise RuntimeError(f"Expected a single linux/amd64 image: {ref}")
        _, metadata = manifest(name, linux[0]["digest"], password)
    docker("pull", "--platform=linux/amd64", ref)
    actual = inspect(ref)
    if (actual["RootFS"]["Layers"] != expected["RootFS"]["Layers"]
            or actual["Config"].get("Labels") != expected["Config"].get("Labels")
            or digest not in {x.split("@")[-1] for x in actual["RepoDigests"]}):
        raise RuntimeError(f"Pulled image mismatch: {ref}")
    try:
        public = manifest(name, tag)
        if not public or public[0] != digest:
            raise RuntimeError("Anonymous manifest mismatch")
        access = "anonymous"
    except urllib.error.HTTPError as exc:
        if exc.code not in {401, 403}:
            raise
        access = "login-required"
    report = f"Verified {ref} {digest} linux/amd64 {access} config={metadata['config']['digest']}"
    print(report, flush=True)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as output:
        print("- " + report, file=output)


def main():
    if os.environ.get("GITHUB_REPOSITORY") != "Gatanozoa/freecad-nas" or os.environ.get("GITHUB_REF") != "refs/heads/sculta":
        raise SystemExit("Only the sculta release branch may publish.")
    command = sys.argv[1]
    if command not in {"check", "publish"}:
        raise SystemExit("Expected check or publish")
    password = os.environ.pop("GH_TOKEN")
    pending = []
    for key, (package, tag) in RELEASE.items():
        name = "gatanozoa/" + package
        existing = manifest(name, tag, password)
        if existing:
            raise SystemExit(f"Refusing to overwrite {name}:{tag} at {existing[0]}")
        print(f"Free: {name}:{tag}", flush=True)
        if command == "publish":
            local = "sculta-ci:" + key
            image = inspect(local)
            labels = image["Config"]["Labels"]
            if labels.get("org.opencontainers.image.revision") != os.environ["GITHUB_SHA"] or labels.get("org.opencontainers.image.version") != tag:
                raise SystemExit("Unexpected source revision or release version")
            pending.append((local, name, tag, image))
    if not pending:
        return
    with tempfile.TemporaryDirectory() as folder:
        os.environ["DOCKER_CONFIG"] = folder
        docker("login", "ghcr.io", "--username", os.environ["GITHUB_ACTOR"], "--password-stdin", input=password)
        for local, name, tag, image in pending:
            ref = f"ghcr.io/{name}:{tag}"
            docker("tag", local, ref)
            if manifest(name, tag, password):
                raise SystemExit(f"Refusing concurrent write to {ref}")
            pushed = docker("push", ref, stdout=subprocess.PIPE).stdout
            result = re.search(r"digest:\s*(sha256:[a-f0-9]{64})", pushed)
            if not result:
                raise RuntimeError(f"Registry did not confirm the digest of {ref}")
            verify(name, tag, password, image, result.group(1))


if __name__ == "__main__":
    main()
