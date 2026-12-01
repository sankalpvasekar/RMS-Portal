(() => {
  const svg=document.getElementById('grade-trend');
  const data=document.getElementById('grade-trend-data');
  if(!svg||!data)return;
  const values=JSON.parse(data.textContent).filter(p=>p.percentage!==null);
  const ns='http://www.w3.org/2000/svg';
  function element(tag,attrs,text){const node=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))node.setAttribute(k,String(v));if(text)node.textContent=text;svg.appendChild(node);return node;}
  for(const n of [0,25,50,75,100]){const y=195-n*1.7;element('line',{x1:40,y1:y,x2:620,y2:y,stroke:'#e1e8f0'});element('text',{x:4,y:y+4,fill:'#526174','font-size':12},n+'%');}
  if(!values.length){element('text',{x:80,y:110,fill:'#526174'},'No published trend data');return;}
  const points=values.map((p,i)=>({x:values.length===1?330:45+i*565/(values.length-1),y:195-Number(p.percentage)*1.7,p}));
  element('polyline',{points:points.map(p=>p.x+','+p.y).join(' '),fill:'none',stroke:'#1e5aa8','stroke-width':3});
  for(const point of points){const dot=element('circle',{cx:point.x,cy:point.y,r:5,fill:'#0b1f3a',tabindex:0});const title=document.createElementNS(ns,'title');title.textContent=point.p.label+': '+point.p.percentage+'%';dot.appendChild(title);}
})();
