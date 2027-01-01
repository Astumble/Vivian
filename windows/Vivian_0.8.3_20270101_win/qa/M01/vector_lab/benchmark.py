"""离屏旋转测试，分别记录帧回调、实际绘制次数和绘制耗时。"""
import json
from PySide6.QtCore import QTimer

SCRIPT = """
(()=>{
 if (typeof scene==='undefined'||!scene.frame||!scene.drawn.length||busy)return false;
 window.__result=null;
 const screen=[innerWidth*devicePixelRatio,innerHeight*devicePixelRatio];
 const d=[], costs=[], orig=scene.animate;
 const record=t=>{const now=performance.now(),last=scene.last;
   scene.yaw=(now-start)*.0007-.8;
   orig.call(scene,t);
   if(scene.last!==last){d.push(performance.now());costs.push(performance.now()-now)}
 };
 scene.animate=record;
 let callbacks=0, start=performance.now();
 function loop(){
   callbacks++;
   let ms=performance.now()-start;
   if(ms<4200){requestAnimationFrame(loop);return}
   scene.animate=orig;
   costs.sort((a,b)=>a-b);
   let gaps=d.slice(1).map((t,i)=>t-d[i]).sort((a,b)=>a-b);
   let p=(a,k)=>Number(a[Math.floor(a.length*k)].toFixed(2));
   const vector={screen,area:[scene.el.width,scene.el.height],nodes:scene.nodes.length,
     elapsed_ms:Math.round(ms),draws:d.length,raf_fps:+(1000*callbacks/ms).toFixed(2),
     draw_fps:+(1000*(d.length-1)/(d.at(-1)-d[0])).toFixed(2),
     p50_ms:p(costs,.5),p95_ms:p(costs,.95),interval_p95_ms:p(gaps,.95)};
   $('toTrain').click();
   setTimeout(()=>{
     const stack=viz.stack,times=[],render=[];
     viz.stack=(...args)=>{
       const t=performance.now();stack(...args);
       times.push(performance.now());render.push(times.at(-1)-t)
     };
     $('spin').click();
     setTimeout(()=>{
       $('spin').click();viz.stack=stack;
       const gap=times.slice(1).map((t,i)=>t-times[i]).sort((a,b)=>a-b);
       render.sort((a,b)=>a-b);
       const attention={area:[$('stack').width,$('stack').height],draws:times.length,
         draw_fps:+(1000*(times.length-1)/(times.at(-1)-times[0])).toFixed(2),
         p50_ms:p(render,.5),p95_ms:p(render,.95),interval_p95_ms:p(gap,.95)};
       window.__result=JSON.stringify({vector,attention})
     },4200)
   },500)
 }
 requestAnimationFrame(loop);return true;
})()
"""


def benchmark(view, app, errors: list) -> None:
    from .smoke import run_steps, vector_steps
    from .train_smoke import training_steps

    page = view.page()
    def finished(result):
        if result:
            print("MEASURE", json.dumps(json.loads(result)), flush=True)
            app.exit(0)
        else:
            QTimer.singleShot(300, poll)

    def poll():
        page.runJavaScript("window.__result", finished)

    def start():
        page.runJavaScript(SCRIPT, lambda ok: QTimer.singleShot(600, poll if ok else start))

    run_steps(view, app, errors, training_steps() + vector_steps(), finished=start)
