"""Small local web service: detection overlays as JSON and a live player page (WebRTC video + overlay canvas)."""
import html
import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

import config
from src import streaming
from src.species_icons import icon_for

PLAYER = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>__NAME__</title>
<link rel=stylesheet href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;600&family=Barlow+Condensed:wght@700&display=swap">
<style>
html,body{margin:0;background:#050d0a;height:100%;overflow:hidden;font:600 14px Barlow,system-ui,sans-serif;color:#f3efe2}
video,canvas{position:absolute;inset:0;width:100%;height:100%}video{object-fit:contain;opacity:0;transition:opacity .8s}video.on{opacity:1}
.hud{position:absolute;display:flex;gap:8px;align-items:center;text-shadow:0 1px 6px #000}
.tl{left:28px;top:26px}.tr{right:28px;top:26px}.bl{left:28px;bottom:26px}.br{right:28px;bottom:26px}
.chip{background:#04100dc9;border-radius:999px;padding:5px 13px}.chip::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:8px;background:#ffc24a}
.chip.ok::before{background:#6fe39d}.rec::before{background:#ff4d3d;animation:p 1.2s ease-in-out infinite}@keyframes p{50%{opacity:.2}}
button{font:inherit;color:inherit;background:#04100dc9;border:0;border-radius:999px;padding:6px 14px;cursor:pointer}button:hover{background:#c2590e}button:focus-visible{outline:3px solid #ffc24a}
.c{position:absolute;width:30px;height:30px;border:0 solid #f3efe2b0}.c1{left:10px;top:10px;border-width:3px 0 0 3px}.c2{right:10px;top:10px;border-width:3px 3px 0 0}
.c3{left:10px;bottom:10px;border-width:0 0 3px 3px}.c4{right:10px;bottom:10px;border-width:0 3px 3px 0}
#none{position:absolute;inset:0;display:grid;place-content:center;text-align:center;gap:6px}#none b{font:700 34px "Barlow Condensed",system-ui,sans-serif}#none span{color:#c5d3c8;font-weight:400}
[hidden]{display:none!important}@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style>
<video id=v autoplay muted playsinline></video><canvas id=c></canvas><i class="c c1"></i><i class="c c2"></i><i class="c c3"></i><i class="c c4"></i>
<div id=none><b id=nt>Connecting</b><span>The picture appears here by itself.</span></div>
<div class="hud tl"><span class=chip id=st>connecting</span><span>__NAME__</span></div>
<div class="hud tr"><span id=clock></span><button id=full type=button>Full screen</button></div>
<div class="hud bl"><span class="chip rec" id=rec hidden>Recording this visit</span></div><div class="hud br"><span id=gps></span></div>
<script>
const CAM="__CAM__", MEDIA="__MEDIA__", $=i=>document.getElementById(i), v=$('v'), c=$('c');
let pc=null, lastTime=-1, lastMove=Date.now(), size=[0,0], shown=[], seenT=0;
function state(t,ok){$('st').textContent=t; $('st').classList.toggle('ok',ok); v.classList.toggle('on',ok); $('none').hidden=ok; if(!ok)$('nt').textContent=t==='connecting'?'Connecting':'No signal';}
async function connect(){
  try{ if(pc) pc.close(); }catch(e){}
  state('connecting',false);
  pc=new RTCPeerConnection();
  pc.addTransceiver('video',{direction:'recvonly'});
  pc.ontrack=e=>{v.srcObject=e.streams[0];};
  const done=new Promise(r=>{pc.onicegatheringstatechange=()=>{if(pc.iceGatheringState==='complete')r();};setTimeout(r,2000);});
  await pc.setLocalDescription(await pc.createOffer()); await done;
  const r=await fetch(`${MEDIA}/${CAM}/whep`,{method:'POST',headers:{'Content-Type':'application/sdp'},body:pc.localDescription.sdp});
  if(!r.ok) throw new Error('stream not available');
  await pc.setRemoteDescription({type:'answer',sdp:await r.text()});
}
async function keepAlive(){ // reconnect whenever the stream is missing or frozen
  const stalled=Date.now()-lastMove>6000;
  if(!pc||['failed','closed','disconnected'].includes(pc.connectionState)||stalled){
    try{await connect(); lastMove=Date.now();}catch(e){state('no signal, trying again',false);}
  }
}
setInterval(keepAlive,3000); keepAlive();
v.addEventListener('timeupdate',()=>{if(v.currentTime!==lastTime){lastTime=v.currentTime;lastMove=Date.now();state('Live',true);}});
$('full').onclick=()=>{document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen().catch(()=>{});};
document.addEventListener('fullscreenchange',()=>{$('full').textContent=document.fullscreenElement?'Leave full screen':'Full screen';});
setInterval(()=>{$('clock').textContent=new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'});},500);
async function poll(){
  try{
    const o=await (await fetch(`/api/overlay/${CAM}`)).json(), fresh=Date.now()/1000-o.t<2&&o.w;
    $('rec').hidden=!o.recording; $('gps').textContent=o.gps==='ok'?'Location received':o.gps?'Waiting for location':'';
    if(o.w)size=[o.w,o.h];
    const mid=b=>[(b[0]+b[2])/2,(b[1]+b[3])/2];
    if(!fresh)shown=[];
    else if(o.t!==seenT){seenT=o.t;
      shown=o.dets.map(d=>{ // the same animal as before? Then keep its frame and learn how fast it moves: checking a picture takes time, the animal does not wait
        const m=mid(d.box), w=d.box[2]-d.box[0], old=shown.find(s=>s.label===d.label&&Math.hypot(mid(s.to)[0]-m[0],mid(s.to)[1]-m[1])<w), dt=old?Math.max(.08,o.ft-old.ft):1;
        return {...d,to:d.box,ft:o.ft,v:d.box.map((p,i)=>old?old.v[i]*.35+Math.max(-w,Math.min(w,(p-old.to[i])/dt))*.65:0),at:old?old.at:d.box.slice(),a:old?old.a:0};});}
  }catch(e){shown=[];}
  setTimeout(poll,200);
}
poll();
function draw(){
  const W=c.clientWidth,H=c.clientHeight,q=devicePixelRatio||1; if(c.width!==Math.round(W*q)||c.height!==Math.round(H*q)){c.width=Math.round(W*q);c.height=Math.round(H*q);}
  const g=c.getContext('2d'); g.setTransform(q,0,0,q,0,0); g.clearRect(0,0,W,H);
  const vw=v.videoWidth||size[0]||16, vh=v.videoHeight||size[1]||9, s=Math.min(W/vw,H/vh), X=(W-vw*s)/2, Y=(H-vh*s)/2, k=s*vw/(size[0]||vw);
  for(const d of shown){
    const lead=Math.max(0,Math.min(.9,Date.now()/1000-d.ft));
    d.at=d.at.map((p,i)=>p+(d.to[i]+d.v[i]*lead-p)*.2); d.a=Math.min(1,d.a+.08);
    const [x1,y1,x2,y2]=d.at, x=X+x1*k, y=Y+y1*k, w=(x2-x1)*k, h=(y2-y1)*k, e=Math.min(w,h)*.24;
    g.globalAlpha=d.a; g.strokeStyle=d.color; g.lineWidth=4; g.lineCap='round'; g.shadowColor='#000a'; g.shadowBlur=6; g.beginPath();
    for(const [a,b,i,j] of [[x,y,1,1],[x+w,y,-1,1],[x,y+h,1,-1],[x+w,y+h,-1,-1]]){g.moveTo(a+i*e,b);g.lineTo(a,b);g.lineTo(a,b+j*e);} g.stroke(); g.shadowBlur=0;
    const t=`${d.icon} ${d.label}  ${Math.round(d.score*100)}%`; g.font='600 15px Barlow,system-ui,sans-serif'; const tw=g.measureText(t).width+22, ty=y>40?y-36:y+8;
    g.fillStyle='#04100de6'; g.beginPath(); g.roundRect(x,ty,tw,28,14); g.fill(); g.fillStyle='#f3efe2'; g.fillText(t,x+11,ty+19); g.globalAlpha=1;
  }
  requestAnimationFrame(draw);
}
draw();
</script>"""


def create_app(workers):
    """workers: {camera_id: CameraWorker}"""
    app = FastAPI(title="WildID live", docs_url=None, redoc_url=None)

    def worker(cam):
        for k, w in workers.items():
            if streaming.path_name(k) == streaming.path_name(cam):
                return w
        raise HTTPException(404, "unknown camera")

    @app.get("/api/overlay/{cam}")
    def overlay(cam: str):
        w = worker(cam)
        dets = [{**d, "icon": icon_for(d["label"])[0], "color": icon_for(d["label"])[1]} for d in w.overlay["dets"]]
        # no coordinates here: people without the right to see them can open the player too
        return {**w.overlay, "dets": dets, "connected": w.connected, "recording": bool(w.recorder and w.recorder.cur),
                "gps": w.gps.state if w.gps else None}

    @app.get("/api/status")
    def status():
        return {"time": time.time(), "cameras": [w.status() for w in workers.values()]}

    @app.get("/api/events")
    def events(limit: int = 20):
        evs = sorted((e for w in workers.values() for e in w.events), key=lambda e: e["timestamp"], reverse=True)
        return evs[:max(1, min(limit, 200))]

    @app.get("/player/{cam}", response_class=HTMLResponse)
    def player(cam: str):
        w = worker(cam)
        media = f"http://127.0.0.1:{config.STREAM_WEBRTC_PORT}"
        name = html.escape(w.camera.get("name") or w.camera["camera_id"])
        return PLAYER.replace("__CAM__", streaming.path_name(cam)).replace("__MEDIA__", media).replace("__NAME__", name)

    return app
