import {geometrySketch} from './geometry-sketch.js?v=0.11.0';

const lengthUnits={
  mm:1, 毫米:1, cm:10, 厘米:10, m:1000, 米:1000,
  in:25.4, inch:25.4, 英寸:25.4, 'µm':.001, 'μm':.001, 微米:.001
};

export function readDimension(text){
  const match=/^([Øø⌀∅ΦφRr±]?\s*)([+-]?(?:\d+(?:\.\d+)?|\.\d+))(\s*(?:mm|cm|m|in|inch|µm|μm|毫米|厘米|米|英寸|微米|°|度|%|个|件|处|孔|键)?)$/i.exec(text.trim());
  if(!match)return null;
  const [,prefix,number,suffix]=match;
  const value=Number(number);
  const decimals=(number.split('.')[1]||'').length;
  const unit=suffix.trim().toLowerCase();
  return Number.isFinite(value)?{value,decimals,prefix,suffix,unit,scale:lengthUnits[unit]}:null;
}

function inMillimeters(text){
  const dimension=readDimension(text);
  const scale=dimension?.scale??(dimension?.unit===''?1:0);
  return dimension?dimension.value*scale:0;
}

function overallSize(text){
  const dimensions=text.split(/\s*[×xX*]\s*/).map(readDimension);
  if(dimensions.length!==3||!dimensions.every(d=>d&&(d.scale||!d.unit)))return [];
  const trailingScale=dimensions[2].scale??1;
  return dimensions.map(d=>d.value*(d.scale??trailingScale));
}

function inferShape(text){
  if(/手托|腕托/.test(text))return 'wedge';
  if(/球体|球形|圆球/.test(text))return 'sphere';
  if(/圆柱|柱体|圆筒|套筒|轴套|衬套|管套|圆管|圆台|圆锥|圆盘|圆形板|圆环|垫圈|法兰|圆盖/.test(text))return 'cylinder';
  if(/矩形板|方板|平板|板件|连接板|底板|长方体/.test(text))return 'box';
}

export function dimensionSketch(canvas,caption,parameters,values,job){
  const context=canvas.getContext('2d');
  const geometry=job.plan?.geometry;
  const geometryView=geometry?geometrySketch(geometry,parameters,values,readDimension):null;
  const draft=job.plan?.draft;
  const lastRequest=job.prompt?.split('\n本次补充或修改：\n').at(-1);
  const descriptions=[job.plan?.summary,lastRequest,job.name];
  const description=descriptions.join(' ');
  const suppliedShape=['box','wedge','cylinder','sphere','flange'].includes(draft?.shape)?draft.shape:null;
  const knownShape=suppliedShape||descriptions.map(inferShape).find(Boolean);
  const names=parameters.map(p=>p.name.replace(/\s*[（(]可选[）)]\s*$/,'').trim());
  const indexFor=(field,pattern)=>{
    const mapped=parameters.findIndex(p=>p.name===draft?.dimensions?.[field]);
    return mapped>=0?mapped:names.findIndex(name=>pattern.test(name));
  };
  const diameterIndex=indexFor('diameter',/^(?:套筒|轴套|衬套|圆柱|圆盘|圆环|圆管|球体|整体|零件|主体|外形|底面|底部|下端|大端)?(?:外径|直径|外半径|半径)$/);
  const lengthIndex=indexFor('length',/^(?:手托|腕托|板材|底板|板|零件|外形|整体|主体)?(?:总长|长度|长)$/);
  const depthIndex=indexFor('width',/^(?:手托|腕托|底板|板材|板|零件|外形|整体|主体)?(?:总宽|宽度|宽|前后深度|深度|进深)$/);
  const axialHeight=/^(?:圆柱|套筒|圆盘|圆台|圆管|零件|主体|整体)?(?:轴向长度|轴长|总长|长度|长|总高|高度|高|总厚|厚度|厚)$/;
  const heightIndex=indexFor('height',axialHeight);
  const flange={
    diameter:indexFor('flange_diameter',/^(?:底部|底面|底座|下部|基座)?法兰(?:盘)?(?:最大)?(?:外径|直径|外半径|半径)$/),
    thickness:indexFor('flange_thickness',/^(?:底部|底面|底座|下部|基座)?法兰(?:盘)?(?:厚度|厚|高度|高)$/),
    body:indexFor('body_diameter',/^(?:主筒|主圆筒|主圆柱|主体|筒身|筒体|圆筒|凸台)(?:最大)?(?:外径|直径|外半径|半径)$/),
    height:indexFor('total_height',/^(?:零件|整体|总体|外形)?(?:总高度|总高|高度)$/),
    thread:indexFor('thread_major_diameter',/^(?:内螺纹|螺纹孔|螺纹)(?:大径|公称直径)$/),
    lugCount:indexFor('lug_count',/^(?:凸耳|耳片)(?:数量|个数|数)$/),
    lugWidth:indexFor('lug_width',/^(?:凸耳|耳片)(?:周向|切向)?(?:宽度|宽)$/),
    lugTop:indexFor('lug_top_height',/^(?:凸耳|耳片)(?:顶面|顶部|顶端|顶)(?:高度|高)$/)
  };
  // Previously saved cards may describe the steps of a flange without a draft mapping.
  const hasFlange=[flange.diameter,flange.thickness,flange.body,flange.height].every(index=>index>=0);
  const useFlange=hasFlange&&(!suppliedShape||suppliedShape==='cylinder');
  const shape=useFlange?'flange':knownShape||(diameterIndex>=0&&heightIndex>=0?'cylinder':'box');
  const namedLugs=description.match(/(\d{1,2}|[一二两三四五六七八九十])\s*(?:个|处)\s*(?:凸耳|耳片)/)?.[1];
  const namedLugCount=namedLugs==='两'?2:Number(namedLugs)||'一二三四五六七八九十'.indexOf(namedLugs)+1;
  const wrist=shape==='wedge';
  const frontIndex=wrist
    ? indexFor('front_height',/(?:人体|手掌侧|手腕侧|用户侧).*高|^(?:手托|腕托)?(?:前侧|前端|近端|前).*高/)
    : indexFor('height',/^(?:板材|底板|板|零件|整体|外形|主体)?(?:总厚|厚度|厚|总高|高度|高)$/);
  const backIndex=wrist?indexFor('back_height',/(?:靠近?键盘|键盘侧).*高|^(?:手托|腕托)?(?:后侧|后端|远端|后).*高/):frontIndex;
  const topIndex=indexFor('top_diameter',/^(?:顶面|顶部|顶端|上端|小端)(?:外径|直径|半径)$/);
  let holeIndex=indexFor('hole_diameter',['cylinder','flange'].includes(shape)
    ? /^(?:内径|内孔(?:直径|径)|轴孔(?:直径|径)|(?:中心|中央)(?:贯穿|通)?孔(?:直径|径))$/
    : /^(?:中心|中央)(?:贯穿|通)?孔(?:直径|径)$/);
  if(holeIndex<0&&/(?:中心|中央).{0,10}孔/.test(description))holeIndex=names.findIndex(name=>/^(?:孔径|通孔直径)$/.test(name));
  const overallIndex=names.findIndex(name=>/^(?:(?:零件|主体|整体|外形|板件|包络)?尺寸|长\s*[×x]\s*宽\s*[×x]\s*(?:高|厚))$/.test(name));
  const lengthAt=index=>inMillimeters(values[index]||'');
  const diameterAt=index=>lengthAt(index)*(/半径/.test(names[index])||/^\s*r/i.test(values[index]||'')?2:1);
  let yaw=.48,zoom,focus=-1,pointerX,frame=0;

  function draw(){
    frame=0;
    const width=canvas.clientWidth,height=canvas.clientHeight;
    if(!width||!height)return;
    if(!context){
      caption.textContent='此浏览器无法绘制草模';
      return;
    }
    const density=Math.min(devicePixelRatio||1,2);
    const pixelWidth=Math.round(width*density),pixelHeight=Math.round(height*density);
    if(canvas.width!==pixelWidth||canvas.height!==pixelHeight){
      canvas.width=pixelWidth;
      canvas.height=pixelHeight;
    }
    context.setTransform(density,0,0,density,0,0);
    context.clearRect(0,0,width,height);
    context.lineJoin='round';
    context.lineWidth=1;
    if(geometryView){
      let preview;
      try{
        preview=geometryView.draw(context,width,height,yaw);
      }catch(error){
        if(!(error instanceof RangeError))throw error;
      }
      if(!preview?.painted){
        caption.textContent='当前尺寸组合无法预览';
        return;
      }
      const details=geometry.details?.length?' · 完整建模时补做'+geometry.details.join('、'):'';
      const adjustment=focus>=0&&!preview.used.includes(focus)?' · '+names[focus]+'在建模时体现':'';
      caption.textContent='结构草模'+details+adjustment;
      return;
    }
    const represented=drawModel(width,height);
    if(!represented){
      const firstNumeric=values.findIndex(value=>readDimension(value));
      drawDimension(width,height,focus<0?Math.max(0,firstNumeric):focus);
    }else if(focus>=0&&!represented.includes(focus)){
      caption.textContent+=' · '+names[focus]+'在建模时体现';
    }
  }

  function drawModel(width,height){
    if(shape==='flange'){
      const represented=drawFlange(width,height);
      if(represented)return represented;
    }
    const diameter=diameterAt(diameterIndex);
    if(shape==='sphere'&&diameter>0){
      drawSphere(width,height,diameter);
      caption.textContent='球体草模 · 外形';
      return [diameterIndex];
    }
    const axialLength=lengthAt(heightIndex);
    if(shape==='cylinder'&&diameter>0&&axialLength>0){
      const top=readDimension(values[topIndex]||'')?diameterAt(topIndex):diameter;
      const hole=diameterAt(holeIndex);
      const fitsHole=hole>0&&hole<Math.min(diameter,top);
      const project=projection(width,height,Math.max(diameter,top),axialLength);
      drawRound(project,diameter,top,0,axialLength,fitsHole?hole:0);
      caption.textContent=hole&&!fitsHole?'圆件草模 · 内径超出外径':fitsHole?'圆件草模 · 外形与轴孔':'圆件草模 · 外形';
      return [diameterIndex,heightIndex,topIndex,holeIndex];
    }
    const [overallLength,overallWidth,overallHeight]=overallSize(values[overallIndex]||'');
    const length=lengthAt(lengthIndex)||overallLength;
    const depth=lengthAt(depthIndex)||overallWidth;
    const front=lengthAt(frontIndex)||(!wrist&&overallHeight);
    const back=lengthAt(backIndex)||(!wrist&&overallHeight);
    if(!(Math.min(length,depth,front,back)>0))return null;
    const hole=shape==='box'?diameterAt(holeIndex):0;
    const fitsHole=hole>0&&hole<Math.min(length,depth);
    drawSolid(width,height,length,depth,front,back,fitsHole?hole:0);
    if(wrist)caption.textContent=/手托|腕托/.test(description)?'手托草模 · 外形与斜面':'斜面草模 · 外形与斜面';
    else if(shape==='box'&&knownShape)caption.textContent=hole&&!fitsHole?'板件草模 · 孔径超出板面':fitsHole?'板件草模 · 外形与中心孔':'板件草模 · 外形';
    else caption.textContent='外包络草模 · 长宽高';
    return [lengthIndex,depthIndex,frontIndex,backIndex,overallIndex,shape==='box'?holeIndex:-1];
  }

  function scaledToFit(fit){
    zoom??=fit*.82;
    return Math.min(zoom,fit);
  }

  function projection(width,height,span,z){
    const cos=Math.cos(yaw),sin=Math.sin(yaw);
    const scale=scaledToFit(Math.min(width*.88/span,height*.78/(span*.42+z)));
    return ([x,y,heightAtPoint])=>[
      width/2+(x*cos-y*sin)*scale,
      height/2+((x*sin+y*cos)*.42-(heightAtPoint-z/2)*.9)*scale
    ];
  }

  function face(project,vertices,fill,stroke){
    context.beginPath();
    vertices.forEach((vertex,i)=>{
      const [x,y]=project(vertex);
      if(i)context.lineTo(x,y);
      else context.moveTo(x,y);
    });
    context.closePath();
    context.fillStyle=fill;
    context.fill();
    if(stroke){
      context.strokeStyle=stroke;
      context.stroke();
    }
  }

  function ring(diameter,z){
    return Array.from({length:48},(_,i)=>{
      const angle=i*Math.PI/24;
      return [diameter/2*Math.cos(angle),diameter/2*Math.sin(angle),z];
    });
  }

  function drawSolid(width,height,length,depth,front,back,hole){
    const cos=Math.cos(yaw),sin=Math.sin(yaw);
    const project=projection(width,height,Math.hypot(length,depth),Math.max(front,back));
    const top=[[-length/2,-depth/2,back],[length/2,-depth/2,back],
      [length/2,depth/2,front],[-length/2,depth/2,front]];
    for(const [first,last] of [[0,1],[1,2],[2,3],[3,0]]){
      const a=top[first],b=top[last];
      if((b[1]-a[1])*sin-(b[0]-a[0])*cos>0){
        face(project,[a,b,[b[0],b[1],0],[a[0],a[1],0]],first%2?'#825235':'#a06842','#d69867');
      }
    }
    face(project,top,'#d69a69','#ffc492');
    if(hole)face(project,ring(hole,front),'#352724','#e4ae87');
  }

  function drawWalls(project,bottom,top){
    const cos=Math.cos(yaw),sin=Math.sin(yaw);
    for(let i=0;i<bottom.length;i++){
      const next=(i+1)%bottom.length;
      const dx=bottom[next][0]-bottom[i][0],dy=bottom[next][1]-bottom[i][1];
      if(dy*sin-dx*cos<=0)continue;
      const light=37+8*(dy*cos+dx*sin)/Math.hypot(dx,dy);
      face(project,[bottom[i],bottom[next],top[next],top[i]],'hsl(25 40% '+light+'%)');
    }
  }

  function drawRound(project,diameter,topDiameter,bottomZ,topZ,hole){
    const bottom=ring(diameter,bottomZ),top=ring(topDiameter,topZ);
    drawWalls(project,bottom,top);
    face(project,top,'#d69a69','#ffc492');
    if(hole)face(project,ring(hole,topZ),'#352724','#e4ae87');
  }

  function drawFlange(width,height){
    const baseDiameter=diameterAt(flange.diameter),baseZ=lengthAt(flange.thickness);
    if(!(baseDiameter>0&&baseZ>0))return null;
    const bodyDiameter=diameterAt(flange.body),topZ=lengthAt(flange.height);
    const threadDiameter=diameterAt(flange.thread);
    const boreIndex=threadDiameter>0?flange.thread:holeIndex;
    const bore=diameterAt(boreIndex);
    const hasBody=bodyDiameter>0&&topZ>baseZ;
    const fitsBore=bore>0&&bore<Math.min(baseDiameter,hasBody?bodyDiameter:baseDiameter);
    const project=projection(width,height,Math.max(baseDiameter,bodyDiameter),Math.max(baseZ,topZ));
    drawRound(project,baseDiameter,baseDiameter,0,baseZ,fitsBore?bore:0);

    const lugCount=flange.lugCount>=0?readDimension(values[flange.lugCount]||'')?.value:namedLugCount;
    const halfWidth=lengthAt(flange.lugWidth)/2,lugZ=lengthAt(flange.lugTop);
    const baseRadius=baseDiameter/2,bodyRadius=bodyDiameter/2;
    const hasLugs=hasBody&&Number.isInteger(lugCount)&&lugCount>0&&lugCount<=24&&
      lugZ>baseZ&&lugZ<=topZ&&baseRadius>bodyRadius&&halfWidth>0&&
      halfWidth<bodyRadius*Math.sin(Math.PI/Math.max(2,lugCount));
    const angles=hasLugs?Array.from({length:lugCount},(_,i)=>2*Math.PI*i/lugCount):[];
    const drawLug=angle=>{
      const outerHalfAngle=Math.asin(halfWidth/baseRadius);
      const innerRadius=Math.max(bodyRadius*.995,halfWidth);
      const innerHalfAngle=Math.asin(halfWidth/innerRadius);
      // Parallel sides meet the same circular outer edge as the base flange.
      const arc=(radius,start,end)=>Array.from({length:9},(_,i)=>{
        const theta=angle+start+(end-start)*i/8;
        return [radius*Math.cos(theta),radius*Math.sin(theta)];
      });
      const outline=[...arc(baseRadius,-outerHalfAngle,outerHalfAngle),
                     ...arc(innerRadius,innerHalfAngle,-innerHalfAngle)];
      const bottom=outline.map(([x,y])=>[x,y,baseZ]);
      const top=outline.map(([x,y])=>[x,y,lugZ]);
      drawWalls(project,bottom,top);
      face(project,top,'#d69a69','#ffc492');
    };

    for(const angle of angles)if(Math.sin(angle+yaw)<0)drawLug(angle);
    if(hasBody)drawRound(project,bodyDiameter,bodyDiameter,baseZ,topZ,fitsBore?bore:0);
    for(const angle of angles)if(Math.sin(angle+yaw)>=0)drawLug(angle);

    const parts=hasLugs?'主筒与 '+lugCount+' 个凸耳':hasBody?'主筒与底部法兰':'底部法兰';
    caption.textContent='法兰草模 · '+parts;
    if(bore&&!fitsBore)caption.textContent+=' · 孔径超出轮廓';
    else if(threadDiameter>0)caption.textContent+=' · 内螺纹按大径示意';
    if(topZ>0&&topZ<=baseZ)caption.textContent+=' · 总高应大于法兰厚度';
    else if(lugCount>0&&!hasLugs)caption.textContent+=' · 凸耳尺寸待核对';
    return [flange.diameter,flange.thickness,flange.body,flange.height,boreIndex,
            flange.lugCount,flange.lugWidth,flange.lugTop];
  }

  function drawSphere(width,height,diameter){
    const radius=diameter/2*scaledToFit(Math.min(width*.8,height*.83)/diameter);
    const x=width/2,y=height/2;
    const light=context.createRadialGradient(x-radius*.34,y-radius*.38,0,x,y,radius);
    light.addColorStop(0,'#ffcc9d');
    light.addColorStop(1,'#95603e');
    context.beginPath();
    context.arc(x,y,radius,0,Math.PI*2);
    context.fillStyle=light;
    context.fill();
  }

  function drawDimension(width,height,index){
    const name=names[index],text=values[index]||'';
    if(!name){
      caption.textContent='补充尺寸后可预览草模';
      return;
    }
    const current=readDimension(text);
    const reference=readDimension(parameters[index].reference_value||parameters[index].value||'');
    caption.textContent='局部尺寸示意 · '+name;
    if(!current||!reference){
      context.fillStyle=getComputedStyle(canvas).color;
      context.textAlign='center';
      context.font='16px sans-serif';
      context.fillText(text||'待补充',width/2,height/2,width-24);
      return;
    }
    const target=Math.abs(current.value),base=Math.abs(reference.value);
    const ratio=target/Math.max(base||1,target*.52);
    const radius=Math.max(2,ratio*Math.min(width,height)*.21);
    context.beginPath();
    context.strokeStyle=getComputedStyle(canvas).getPropertyValue('--accent').trim();
    context.lineWidth=2;
    if(/孔径|直径|半径|圆角/.test(name)){
      context.arc(width/2,height/2,radius,0,Math.PI*2);
    }else{
      const half=ratio*width*.22;
      context.moveTo(width/2-half,height/2);
      context.lineTo(width/2+half,height/2);
      for(const x of [width/2-half,width/2+half]){
        context.moveTo(x,height/2-7);
        context.lineTo(x,height/2+7);
      }
    }
    context.stroke();
  }

  function schedule(){
    if(!frame)frame=requestAnimationFrame(draw);
  }
  canvas.onpointerdown=event=>{
    pointerX=event.clientX;
    canvas.setPointerCapture?.(event.pointerId);
  };
  canvas.onpointermove=event=>{
    if(pointerX==null)return;
    yaw+=(event.clientX-pointerX)*.012;
    pointerX=event.clientX;
    schedule();
  };
  canvas.onlostpointercapture=()=>{pointerX=null};
  const resizeCanvas=()=>{
    zoom=undefined;
    geometryView?.resize();
    schedule();
  };
  const resize=typeof ResizeObserver==='function'?new ResizeObserver(resizeCanvas):null;
  if(resize)resize.observe(canvas);
  else window.addEventListener('resize',resizeCanvas);
  schedule();
  return {
    update(index){focus=index;schedule()},
    dispose(){resize?.disconnect();window.removeEventListener('resize',resizeCanvas);cancelAnimationFrame(frame)}
  };
}
