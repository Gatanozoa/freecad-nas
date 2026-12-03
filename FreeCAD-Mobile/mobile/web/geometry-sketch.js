// Orthographic preview of the same unions, intersections and cuts used in FreeCAD.
const sizeCount={box:3,cylinder:2,cone:3,sphere:1,hex:2,wedge:4};
const operations={'+':(a,b)=>a+b,'-':(a,b)=>a-b,'*':(a,b)=>a*b,'/':(a,b)=>a/b};
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const orient=([x,y,z],axis)=>axis==='x'?[z,x,y]:axis==='y'?[y,z,x]:[x,y,z];
const lightDirection=[-.30,-.52,-.80];
const light=normal=>dot(lightDirection,normal)/Math.hypot(...normal);

function resolveBodies(geometry,parameterIndices,values,readDimension){
  const used=new Set();
  function number(value,depth=0){
    if(depth>6)throw RangeError('尺寸公式层级过多');
    let result=value;
    if(typeof value==='string'){
      const index=parameterIndices.get(value);
      const current=readDimension(values[index]||'');
      if(!current||current.prefix.trim()==='±'||(current.unit&&!current.scale)){
        throw RangeError('缺少可用尺寸');
      }
      used.add(index);
      result=current.value*(current.scale??1);
    }else if(Array.isArray(value)&&value.length===3&&Object.hasOwn(operations,value[0])){
      result=operations[value[0]](number(value[1],depth+1),number(value[2],depth+1));
    }
    if(!Number.isFinite(result)||Math.abs(result)>1_000_000)throw RangeError('尺寸超出范围');
    return result;
  }
  function body(item,allowClip=true){
    const {shape,size,at=[0,0,0],axis='z'}=item;
    if(!Array.isArray(size)||size.length!==sizeCount[shape]||!Array.isArray(at)||at.length!==3||
       !['x','y','z'].includes(axis))throw RangeError('几何体字段不完整');
    const s=size.map(value=>number(value));
    const valid=shape==='cone'?s[2]>0&&Math.min(s[0],s[1])>=0&&Math.max(s[0],s[1])>0:s.every(value=>value>0);
    if(!valid)throw RangeError('尺寸组合无法形成实体');
    const resolved={shape,size:s,at:at.map(value=>number(value)),axis};
    if(item.clip){
      if(!allowClip)throw RangeError('几何体裁切嵌套过深');
      resolved.clip=body(item.clip,false);
    }
    return resolved;
  }
  const add=geometry.add,cut=geometry.cut??[];
  if(!Array.isArray(add)||!add.length||!Array.isArray(cut)||add.length+cut.length>32){
    throw RangeError('几何体数量无效');
  }
  return {add:add.map(item=>body(item)),cut:cut.map(item=>body(item)),used:[...used]};
}

function polyhedron(shape,size){
  if(shape==='box'||shape==='wedge'){
    const [width,depth,front,back=front]=size;
    const planes=[
      [1,0,0,width/2],[-1,0,0,width/2],[0,1,0,depth/2],[0,-1,0,depth/2],
      [0,0,-1,0],[0,(back-front)/depth,1,(front+back)/2]
    ];
    return {planes,width:width/2,depth:depth/2,height:Math.max(front,back)};
  }
  const bottom=size[0]/2;
  const top=shape==='cone'?size[1]/2:bottom;
  const height=size.at(-1);
  const sides=shape==='hex'?6:32;
  const apothem=shape==='hex'?1:Math.cos(Math.PI/sides);
  const radius=shape==='hex'?bottom/Math.cos(Math.PI/sides):Math.max(bottom,top);
  const planes=[[0,0,-1,0],[0,0,1,height]];
  for(let i=0;i<sides;i++){
    const angle=(i+.5)*2*Math.PI/sides;
    planes.push([Math.cos(angle),Math.sin(angle),(bottom-top)*apothem/height,bottom*apothem]);
  }
  return {planes,width:radius,depth:radius,height};
}

function projectedBody(body,basis){
  const {shape,axis,at,size}=body;
  const center=basis.map(vector=>dot(vector,at));
  const clip=body.clip?projectedBody(body.clip,basis):null;
  let bounds,intersect;
  if(shape==='sphere'){
    const [cx,cy,cz]=center,r=size[0]/2;
    bounds=[cx-r,cx+r,cy-r,cy+r];
    intersect=(x,y,out)=>{
      const dx=x-cx,dy=y-cy,remaining=r*r-dx*dx-dy*dy;
      if(remaining<=0)return false;
      const dz=Math.sqrt(remaining);
      out[0]=cz-dz;
      out[1]=cz+dz;
      out[2]=(lightDirection[0]*dx+lightDirection[1]*dy-lightDirection[2]*dz)/r;
      out[3]=(lightDirection[0]*dx+lightDirection[1]*dy+lightDirection[2]*dz)/r;
      return true;
    };
  }else{
    const mesh=polyhedron(shape,size);
    bounds=[Infinity,-Infinity,Infinity,-Infinity];
    for(const x of [-mesh.width,mesh.width]){
      for(const y of [-mesh.depth,mesh.depth]){
        for(const z of [0,mesh.height]){
          const point=orient([x,y,z],axis);
          const sx=center[0]+dot(basis[0],point),sy=center[1]+dot(basis[1],point);
          bounds[0]=Math.min(bounds[0],sx);
          bounds[1]=Math.max(bounds[1],sx);
          bounds[2]=Math.min(bounds[2],sy);
          bounds[3]=Math.max(bounds[3],sy);
        }
      }
    }
    const near=[],far=[],parallel=[];
    for(const [nx,ny,nz,offset] of mesh.planes){
      const normal=orient([nx,ny,nz],axis);
      const projected=basis.map(vector=>dot(vector,normal));
      const [x,y,z]=projected;
      const limit=offset+dot(normal,at);
      if(Math.abs(z)<1e-10)parallel.push([x,y,limit]);
      else (z<0?near:far).push([-x/z,-y/z,limit/z,light(projected)]);
    }
    intersect=(x,y,out)=>{
      for(const [a,b,c] of parallel)if(a*x+b*y>c)return false;
      let start=-Infinity,end=Infinity,front=0,back=0;
      for(const [a,b,c,shade] of near){
        const depth=a*x+b*y+c;
        if(depth>start){start=depth;front=shade}
      }
      for(const [a,b,c,shade] of far){
        const depth=a*x+b*y+c;
        if(depth<end){end=depth;back=shade}
      }
      if(start>=end)return false;
      out[0]=start;out[1]=end;out[2]=front;out[3]=back;
      return true;
    };
  }
  const clippedSpan=new Float64Array(4);
  return {bounds,hit(x,y,out){
    if(x<bounds[0]||x>bounds[1]||y<bounds[2]||y>bounds[3]||!intersect(x,y,out))return false;
    if(!clip)return true;
    if(!clip.hit(x,y,clippedSpan))return false;
    if(clippedSpan[0]>out[0]){out[0]=clippedSpan[0];out[2]=clippedSpan[2]}
    if(clippedSpan[1]<out[1]){out[1]=clippedSpan[1];out[3]=clippedSpan[3]}
    return out[0]<out[1];
  }};
}

export function geometrySketch(geometry,parameters,values,readDimension){
  const parameterIndices=new Map(parameters.map((parameter,index)=>[parameter.name,index]));
  const buffer=document.createElement('canvas');
  const painter=buffer.getContext('2d');
  let zoom;
  let compiledKey,compiled;

  function draw(context,width,height,yaw){
    const key=values.join('\0');
    if(key!==compiledKey){
      compiled=resolveBodies(geometry,parameterIndices,values,readDimension);
      compiledKey=key;
    }
    const cos=Math.cos(yaw),sin=Math.sin(yaw),rise=.46;
    const level=Math.sqrt(1-rise*rise);
    const basis=[[cos,-sin,0],[rise*sin,rise*cos,-level],[-level*sin,-level*cos,-rise]];
    const additives=compiled.add.map(item=>projectedBody(item,basis));
    const subtractions=compiled.cut.map(item=>projectedBody(item,basis));
    const bounds=additives.reduce(([left,right,top,bottom],solid)=>[
      Math.min(left,solid.bounds[0]),Math.max(right,solid.bounds[1]),
      Math.min(top,solid.bounds[2]),Math.max(bottom,solid.bounds[3])
    ],[Infinity,-Infinity,Infinity,-Infinity]);
    const [left,right,top,bottom]=bounds;
    const midX=(left+right)/2,midY=(top+bottom)/2;
    const fit=Math.min(width*.86/(right-left),height*.85/(bottom-top));
    zoom??=fit*.90;
    const scale=Math.min(zoom,fit);
    const sampling=Math.min(1,300/Math.max(width,height));
    const columns=Math.max(1,Math.round(width*sampling)),rows=Math.max(1,Math.round(height*sampling));
    if(buffer.width!==columns||buffer.height!==rows){buffer.width=columns;buffer.height=rows}
    const image=painter.createImageData(columns,rows);
    const output=image.data;
    const span=new Float64Array(4);
    const events=[];
    let painted=0;
    const order=(a,b)=>a[0]-b[0];

    function hits(solids,isCut,x,y){
      for(const solid of solids){
        if(!solid.hit(x,y,span))continue;
        events.push([span[0],1,isCut,span[2]],[span[1],-1,isCut,-span[3]]);
      }
    }

    for(let row=0;row<rows;row++){
      const y=midY+((row+.5)/rows-.5)*height/scale;
      for(let column=0;column<columns;column++){
        const x=midX+((column+.5)/columns-.5)*width/scale;
        events.length=0;
        hits(additives,false,x,y);
        if(!events.length)continue;
        hits(subtractions,true,x,y);
        events.sort(order);
        let material=0,voids=0,index=0;
        while(index<events.length){
          const depth=events[index][0];
          let shade=0;
          // Co-located faces are one event, so joined parts have no false seams.
          do{
            const [,change,isCut,illumination]=events[index++];
            if(isCut)voids+=change;
            else material+=change;
            if(isCut?change<0:change>0)shade=illumination;
          }while(index<events.length&&events[index][0]-depth<1e-7);
          if(material>0&&voids===0){
            const intensity=.47+.53*Math.max(0,shade);
            const pixel=4*(row*columns+column);
            output[pixel]=233*intensity;
            output[pixel+1]=166*intensity;
            output[pixel+2]=111*intensity;
            output[pixel+3]=255;
            painted++;
            break;
          }
        }
      }
    }
    painter.putImageData(image,0,0);
    context.drawImage(buffer,0,0,width,height);
    return {painted,used:compiled.used};
  }

  return {draw,resize(){zoom=undefined}};
}
