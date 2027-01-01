from native_app.live2d.stage import texture
from PySide6.QtGui import QImage


def test_resolution_is_part_of_texture_cache(tmp_path):
    path = tmp_path / "asset.png"
    source = QImage(4352, 64, QImage.Format.Format_RGB32)
    source.fill(0xFFABCDEF)
    assert source.save(str(path))
    for mode, size in ((2048, 2048), (4096, 4096), (8192, 4352), (2048, 2048)):
        image = QImage.fromData(texture(path, path.stat().st_mtime_ns, mode))
        assert image.width() == size


def test_larger_surface_supplies_frames_in_either_direction():
    from pathlib import Path
    import subprocess

    root = Path(__file__).resolve().parents[2]
    code = (root / "app/native_app/live2d/player.js").read_text()
    # Run the actual channel negotiator with two physical viewport sizes.
    js = """
    const assert=require("node:assert/strict");
    const panel={view:"panel",w:1090,h:1426}, pet={view:"pet",w:792,h:1156};
    assert.equal(canShare(panel,pet),true);
    assert.equal(canShare(pet,panel),false);
    assert.equal(canShare(pet,{...panel,w:500,h:700}),true);
    assert.equal(canShare(panel,{...pet,h:1800}),false);
    assert.equal(canShare({...panel,hidden:true},pet),false);
    assert.equal(canShare(pet,{...pet,view:"panel"}),true);
    assert.equal(canShare(panel,{...panel,view:"pet"}),false);
    """
    source = code[code.index("function canShare(") : code.index("function share(app)")]
    subprocess.run([root / "node_modules/node-win-x64/bin/node.exe", "-e", source + js], check=True)


def test_transferred_surface_must_cover_receiver_even_after_resize():
    from pathlib import Path
    import subprocess

    root = Path(__file__).resolve().parents[2]
    code = (root / "app/native_app/live2d/player.js").read_text()
    source = code[code.index("function canShare(") : code.index("function share(app)")]
    js = """
    const assert=require("node:assert/strict");
    const box={view:"pet",w:792,h:1156};
    assert.equal(canShare(surface("panel",{width:1090, height:1426}),box),true);
    assert.equal(canShare(surface("panel",{width:700,height:1400}),box),false);
    assert.equal(canShare(surface("panel",{width:1090,height:1426}),{...box,h:1600}),false);
    """
    subprocess.run([root / "node_modules/node-win-x64/bin/node.exe", "-e", source + js], check=True)


def test_dynamic_density_recovers_and_rejects_unhelpful_downshift():
    from pathlib import Path
    import subprocess

    root = Path(__file__).resolve().parents[2]
    code = (root / "app/native_app/live2d/player.js").read_text()
    source = code[code.index("function resolutionPolicy(") : code.index("function surface(")]
    js = """
    const assert=require("node:assert/strict");
    let policy=resolutionPolicy(4096);
    function sample(value, n){
      let density;
      for(let i=0;i<n;i++)density=policy(value);
      return density;
    }
    for(let i=0;i<3;i++){
      assert.equal(sample(34,10),1);
      assert.equal(sample(14,5),.85);
      assert.equal(sample(32,6),1);
    }
    policy=resolutionPolicy(4096);
    assert.equal(sample(16,5),.85);
    assert.equal(sample(17,9),1);
    assert.equal(sample(14,45),1);
    policy=resolutionPolicy(8192);
    assert.equal(sample(10,18),1);
    """
    subprocess.run([root / "node_modules/node-win-x64/bin/node.exe", "-e", source + js], check=True)


def test_shared_worker_pairs_only_opposite_views_and_reconnects():
    from pathlib import Path
    import subprocess

    root = Path(__file__).resolve().parents[2]
    js = """
    const assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs");
    let pair=0;
    class MessageChannel {
      constructor(){this.port1={key:++pair}; this.port2={key:pair};}
    }
    const context={MessageChannel};
    vm.runInNewContext(fs.readFileSync(process.argv[1],"utf8"),context);
    function attach(view){
      const ports=[];
      const client={postMessage:(name,[port])=>ports.push(port.key),close:()=>client.closed=true,ports};
      context.onconnect({ports:[client]});
      client.onmessage({data:view});
      return client;
    }
    const one=attach("panel");
    const other=attach("other");
    assert.equal(pair,0);
    const pet=attach("pet");
    assert.deepEqual(one.ports,[1]);
    assert.deepEqual(pet.ports,[1]);
    const two=attach("panel");
    assert.equal(one.closed,true);
    assert.deepEqual(two.ports,[2]);
    assert.deepEqual(pet.ports,[1,2]);
    assert.deepEqual(other.ports,[]);
    """
    subprocess.run(
        [
            root / "node_modules/node-win-x64/bin/node.exe",
            "-e",
            js,
            root / "app/native_app/live2d/link.js",
        ],
        check=True,
    )


def test_frame_transfer_falls_back_and_bounds_inflight_bitmaps():
    from pathlib import Path
    import subprocess

    root = Path(__file__).resolve().parents[2]
    code = (root / "app/native_app/live2d/player.js").read_text(encoding="utf8")
    source = code[code.index("function frameLink(") : code.index("function share(app)")]
    js = """
    const assert=require("node:assert/strict");
    let clock=250,control,frames=0,seen=0;
    const performance={now:()=>clock};
    const empty=frameLink("panel","pair",()=>{});
    assert.equal(empty.offer({image:{}}),false);
    global.SharedWorker=class {
      constructor(){control=this.port={postMessage(){},close(){}};}
    };
    const live=frameLink("panel","pair",()=>seen++);
    const port={postMessage(msg,list){if(msg.image){assert.equal(msg.image,list[0]);frames++}},close(){}};
    control.onmessage({ports:[port]});
    assert.equal(live.offer({image:{}}),false);
    port.onmessage({data:{direct:true}});
    for(let i=0;i<8;i++)assert.equal(live.offer({image:{}}),true);
    assert.equal(frames,3);
    port.onmessage({data:{ack:true}});
    live.offer({image:{}});
    assert.equal(frames,4);
    port.onmessage({data:{image:{}}});
    assert.equal(seen,1);
    clock+=1100;
    assert.equal(live.offer({image:{}}),false);
    live.close();
    assert.equal(live.offer({image:{}}),false);
    """
    subprocess.run([root / "node_modules/node-win-x64/bin/node.exe", "-e", source + js], check=True)
