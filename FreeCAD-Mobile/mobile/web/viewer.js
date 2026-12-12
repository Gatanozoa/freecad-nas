import * as THREE from 'three';
import {STLLoader} from './vendor/STLLoader.js';
import {OrbitControls} from './vendor/OrbitControls.js';

const directions={'立体':[1.5,-1.8,1.4],'正视':[0,-1,0],'俯视':[0,0,1],'右视':[1,0,0]};

export async function mountViewer(host,url){
  const response=await fetch(url);
  if(!response.ok)throw Error('预览文件读取失败，请重试');
  const geometry=new STLLoader().parse(await response.arrayBuffer());
  geometry.center();
  geometry.computeBoundingBox();
  geometry.computeBoundingSphere();
  geometry.computeVertexNormals();
  const size=geometry.boundingBox.getSize(new THREE.Vector3());
  const span=Math.max(size.x,size.y,size.z);
  const scene=new THREE.Scene();
  const mesh=new THREE.Mesh(geometry,new THREE.MeshStandardMaterial({
    color:'#d89f69',roughness:.56,metalness:.18
  }));
  scene.add(mesh,new THREE.HemisphereLight(0xffffff,0x918b8c,1.85));
  const light=new THREE.DirectionalLight(0xfff7ed,2.7);
  light.position.set(-2,-2,4);
  const rim=new THREE.DirectionalLight(0xe6ecff,1.45);
  rim.position.set(3,4,1);
  scene.add(light,rim);

  const renderer=new THREE.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:true});
  renderer.setPixelRatio(Math.min(devicePixelRatio,2));
  const stage=document.createElement('div');
  stage.className='model-stage';
  stage.append(renderer.domElement);
  host.replaceChildren(stage);
  const camera=new THREE.PerspectiveCamera(38,1,span/1000,span*100);
  camera.up.set(0,0,1);
  const controls=new OrbitControls(camera,renderer.domElement);
  const render=()=>renderer.render(scene,camera);
  controls.addEventListener('change',render);
  const toolbar=document.createElement('div');
  toolbar.className='viewer-tools';
  const select=name=>{
    for(const b of toolbar.children)b.setAttribute('aria-pressed',String(name===b.textContent));
  };
  controls.addEventListener('start',()=>select(null));
  // Leave room for the whole part as it rotates, even in a narrow split view.
  const distance=()=>{
    const halfFov=Math.atan(Math.tan(camera.fov*Math.PI/360)*Math.min(1,camera.aspect));
    return 1.08*geometry.boundingSphere.radius/Math.sin(halfFov);
  };
  function view(name){
    camera.position.set(...directions[name]).setLength(distance());
    controls.target.set(0,0,0);
    controls.update();
    select(name);
    render();
  }
  if(host.classList.contains('viewer')){
    const label=document.createElement('span');
    label.className='viewer-label';
    label.textContent='拖动旋转 · 双指缩放';
    for(const name of Object.keys(directions)){
      const button=document.createElement('button');
      button.type='button';
      button.textContent=name;
      button.onclick=()=>view(name);
      toolbar.append(button);
    }
    host.append(label,toolbar);
  }
  function resizeStage(){
    const {clientWidth:w,clientHeight:h}=stage;
    if(!w||!h)return;
    const previousDistance=distance();
    camera.aspect=w/h;
    camera.position.sub(controls.target).multiplyScalar(distance()/previousDistance).add(controls.target);
    camera.updateProjectionMatrix();
    renderer.setSize(w,h);
    render();
  }
  resizeStage();
  view('立体');
  const resize=new ResizeObserver(resizeStage);
  resize.observe(stage);

  function drawings(){
    const out=[],half=span*.65;
    const oldSize=renderer.getSize(new THREE.Vector2());
    renderer.setSize(700,700,false);
    try{
      for(const name of ['正视','俯视','右视']){
        const ortho=new THREE.OrthographicCamera(-half,half,half,-half,span/1000,span*100);
        ortho.up.set(0,name==='俯视'?1:0,name==='俯视'?0:1);
        ortho.position.set(...directions[name]).multiplyScalar(span*3);
        ortho.lookAt(0,0,0);
        renderer.render(scene,ortho);
        out.push({name,url:renderer.domElement.toDataURL('image/png')});
      }
    }finally{
      renderer.setSize(oldSize.x,oldSize.y,false);
      render();
    }
    return out;
  }
  return {
    drawings,
    snapshot(){render();return renderer.domElement.toDataURL('image/png')},
    dispose(){
      resize.disconnect();
      controls.dispose();
      geometry.dispose();
      mesh.material.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      stage.remove();
      toolbar.remove();
      host.querySelector('.viewer-label')?.remove();
    }
  };
}
