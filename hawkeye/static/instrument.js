// The outer hand is the reference clock. The inner hand follows the second recorder.
export function chronograph(canvas) {
  const ctx = canvas.getContext("2d");
  const plate = document.createElement("canvas");
  let sample, image, imageUrl, cacheKey;
  function paint(a, b, known) {
    sample = [a,b,known];
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(devicePixelRatio || 1, 2);
    const w = Math.round(rect.width*dpr), h = Math.round(rect.height*dpr);
    if (!w || !h) return;
    if(canvas.width !== w || canvas.height !== h){canvas.width=w;canvas.height=h;}
    const size=Math.min(w,h)*.91, radius=size/2;
    if(cacheKey!==size){ buildPlate(Math.ceil(size)); cacheKey=size; }
    ctx.setTransform(1,0,0,1,0,0);ctx.clearRect(0,0,w,h);
    ctx.translate(w/2,h/2);ctx.drawImage(plate,-radius,-radius,size,size);
    ctx.scale(radius/160,radius/160);
    const tau=Math.PI*2;
    function ring(r, start, end, color, width){
      ctx.beginPath();ctx.arc(0,0,r,start,end);ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke();
    }
    const angle = s => s/60*tau-Math.PI/2;
    if(known){
      const x=angle(a%60),y=angle(b%60);
      ring(112, y,y+Math.max(.007,((a-b)%60+60)%60)/60*tau,"#ffb386bb",2);
      for(const [v,r,color] of [[a,132,"#86e8f0"],[b,106,"#ffa273"]]){
        ctx.save();ctx.rotate(angle(v%60));ctx.beginPath();ctx.moveTo(-15,-2);ctx.lineTo(r-8,-2);ctx.lineTo(r,0);ctx.lineTo(r-8,2);ctx.lineTo(-15,2);ctx.closePath();ctx.fillStyle=color;ctx.shadowBlur=8;ctx.shadowColor=color;ctx.fill();ctx.restore();
      }
    }
    ring(5,0,tau,"#e9dcd2",3);ctx.fillStyle="#151320";ctx.beginPath();ctx.arc(0,0,3,0,tau);ctx.fill();
  }
  function buildPlate(dim){
    plate.width=plate.height=dim;
    const c=plate.getContext("2d"),tau=Math.PI*2;
    c.translate(dim/2,dim/2);c.scale(dim/320,dim/320);
    function disc(r,fill){c.beginPath();c.arc(0,0,r,0,tau);c.fillStyle=fill;c.fill();}
    function circle(r,color,width){c.beginPath();c.arc(0,0,r,0,tau);c.strokeStyle=color;c.lineWidth=width;c.stroke();}
    function ticks(count,start,end,major,minor){
      for(let i=0;i<count;i++){const big=i%5===0;const a=i/count*tau-Math.PI/2;
        c.beginPath();c.moveTo(Math.cos(a)*(big?start-3:start),Math.sin(a)*(big?start-3:start));c.lineTo(Math.cos(a)*end,Math.sin(a)*end);
        c.lineWidth=big?1.65:.8;c.strokeStyle=big?major:minor;c.stroke();}
    }
    let metal=c.createConicGradient(-1.0,0,0);
    for(const [p,k] of [[0,"#3e374b"],[.12,"#f0cfb3"],[.22,"#564453"],[.38,"#181524"],[.53,"#85a5ad"],[.6,"#343944"],[.76,"#c5a8a5"],[.85,"#4d4554"],[1,"#3e374b"]]) metal.addColorStop(p,k);
    disc(153,metal);circle(153,"#d3b1c980",.9);ticks(320,145,151,"#161424","#201b29b8");
    disc(145,"#131321");circle(143,metal,2);circle(139,"#8f859a80",.8);
    let glass=c.createRadialGradient(-36,-46,3,0,0,138);
    glass.addColorStop(0,"#373348");glass.addColorStop(.6,"#22202f");glass.addColorStop(1,"#10121d");disc(137,glass);
    ticks(120,124,134,"#a6f2f3","#7197a3");ticks(120,99,106,"#ffbd91","#9c776f");
    circle(116,"#7c6b8280",.7);circle(95,"#c0977e75",.7);
    c.font="bold 8px Menlo,monospace";c.textAlign="center";c.textBaseline="middle";
    for(let i=0;i<12;i++){const a=i/12*tau-Math.PI/2;c.fillStyle=i%3?"#bbb4c4":"#f5eae8";c.fillText(String(i*5).padStart(2,"0"),Math.cos(a)*116,Math.sin(a)*116);}
    c.save();c.beginPath();c.arc(0,0,88,0,tau);c.clip();
    if(image){const {img,box}=image;const [l,t,r,b]=box;
      const side=Math.min(img.naturalHeight,Math.max(140,(b-t)*2.85));const sx=Math.max(0,Math.min(img.naturalWidth-side,(l+r-side)/2)),sy=Math.max(0,Math.min(img.naturalHeight-side,(t+b-side)/2));
      c.globalAlpha=.85;c.drawImage(img,sx,sy,side,side,-88,-88,176,176);c.globalAlpha=1;
    }
    for(let j=-88;j<89;j+=3){c.fillStyle="#100d222b";c.fillRect(-88,j,176,.7);}
    const shade=c.createRadialGradient(0,0,26,0,0,89);shade.addColorStop(0,"#19213405");shade.addColorStop(1,"#151223b3");disc(88,shade);c.restore();
    circle(90,metal,2);circle(86,"#d5cdd45e",.8);
    for(const [x,y] of [[-59,-36],[59,-36],[-59,36],[59,36]]){c.strokeStyle="#c8e6e1af";c.lineWidth=1;c.beginPath();c.moveTo(x,y+Math.sign(-y)*7);c.lineTo(x,y);c.lineTo(x+Math.sign(-x)*7,y);c.stroke();}
  }
  new ResizeObserver(()=>{if(sample)paint(...sample)}).observe(canvas);
  return {paint, frame(url,box){
    if(url===imageUrl)return;
    imageUrl=url;image=null;cacheKey=null;
    if(!url)return;
    const img=new Image();img.onload=()=>{if(imageUrl!==url)return;image={img,box};cacheKey=null;if(sample)paint(...sample)};img.src=url;
  }};
}
