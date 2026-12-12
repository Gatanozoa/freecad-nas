ARG PYTHON_BASE=docker.io/library/python:3.13-slim-trixie

FROM rust:1.83-alpine AS sculta-build
ARG SCULTA_REV=739a894047181249f900253cc953dec98a517fd4
RUN apk add --no-cache git musl-dev
WORKDIR /src
RUN git init -q \
    && git fetch --depth=1 https://github.com/Gatanozoa/sculta.git "$SCULTA_REV" \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "$SCULTA_REV"
RUN --mount=type=cache,target=/usr/local/cargo/registry \
    target=$(rustc -vV | sed -n 's/^host: //p') \
    && RUSTFLAGS="-C target-feature=+crt-static" \
       cargo build --locked --profile static-release --target "$target" -p sculta-cli \
    && cp "target/$target/static-release/sculta" /usr/local/bin/sculta

FROM scratch AS sculta-runtime
COPY --from=sculta-build /usr/local/bin/sculta /usr/local/bin/sculta
COPY --from=sculta-build /src/LICENSE /usr/share/licenses/sculta/LICENSE
ENTRYPOINT ["/usr/local/bin/sculta"]

FROM ${PYTHON_BASE} AS api
LABEL org.opencontainers.image.version="2.0.0"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/cad
COPY requirements.txt /opt/cad/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY cad_service /opt/cad/cad_service
RUN mkdir -p /state /artifacts \
    && chown 10001:10001 /state /artifacts \
    && find /opt/cad -type d -exec chmod 0755 {} + \
    && find /opt/cad -type f -exec chmod 0644 {} +
USER 10001:10001
RUN python -c "from cad_service.api import create_app; from cad_service import __version__; assert __version__ == '2.0.0'; from pathlib import Path; [Path('cad_service/web', name).read_bytes() for name in ('index.html','app.js','style.css')]"
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "cad_service.api:application", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]

FROM ${PYTHON_BASE} AS worker
LABEL org.opencontainers.image.title="造物 Sculta Worker" \
      org.opencontainers.image.version="2.0.0"
WORKDIR /opt/cad
COPY --from=sculta-runtime /usr/local/bin/sculta /usr/local/bin/sculta
COPY --from=sculta-runtime /usr/share/licenses/sculta/LICENSE /usr/share/licenses/sculta/LICENSE
COPY SCULTA-SOURCE.md /usr/share/licenses/sculta/SOURCE.md
COPY cad_service /opt/cad/cad_service
RUN install -d -o 10001 -g 10001 /state /artifacts \
    && sculta --version
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/cad
USER 10001:10001
ENTRYPOINT ["python", "-m", "cad_service.worker"]
