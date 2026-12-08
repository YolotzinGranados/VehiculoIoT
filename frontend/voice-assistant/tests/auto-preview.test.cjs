const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../assets/app.js"), "utf8");
function harness() {
  const elements = new Map(), sent = [], handlers = {};
  const document = {hidden:false, addEventListener(){}, querySelectorAll(){return []},
    createElement(){return {setAttribute(){}, append(){}, textContent:""};},
    getElementById(id) { if (!elements.has(id)) elements.set(id,{textContent:"",hidden:false,disabled:false,dataset:{},children:[],
      getContext(){return null;},prepend(){},setAttribute(){},classList:{toggle(){}},addEventListener(event,fn){handlers[id+event]=fn;}}); return elements.get(id); }};
  const context = vm.createContext({document,window:{addEventListener(){}},WebSocket:{OPEN:1},crypto:{randomUUID:()=>"test-id"},setTimeout:()=>1,clearTimeout(){},console});
  vm.runInContext(source + '\n token="test"; voiceSession=true; socket={readyState:1,send:m=>capture(m)}; commands=[{id_comando:1,nombre:"AVANZAR",codigo:1,activo:true}];', Object.assign(context,{capture:m=>sent.push(JSON.parse(m))}));
  return {context,sent,handlers,document,run:s=>vm.runInContext(s,context)};
}
const valid='{valido:true,id_comando:1,comando:"AVANZAR",codigo:1}';
test("automatic preview is WSS only, including with a ready device",()=>{
  const h=harness();h.run('ready=true; sendAutomaticPreview('+valid+',"test");');
  assert.equal(h.sent.length,1);assert.equal(h.sent[0].tipo,"confirmar_prueba_voz");
  h.run('sendAutomaticPreview('+valid+',"test");');assert.equal(h.sent.length,1);
});
test("rejects invalid, stale, hidden and catalog-mismatched previews",()=>{
  const h=harness();
  h.run('sendAutomaticPreview({valido:false},"test");sendAutomaticPreview('+valid+',"old");sendAutomaticPreview({valido:true,id_comando:1,comando:"AVANZAR",codigo:99},"test");');
  h.document.hidden=true;h.run('sendAutomaticPreview('+valid+',"test");');
  assert.equal(h.sent.length,0);
});
test("physical confirm is unavailable for offline proposal",async()=>{
  const h=harness();h.run('proposal='+valid+';proposalExecutable=false;ready=true;refreshVoiceControls();');
  assert.equal(h.document.getElementById("confirmButton").disabled,true);
  assert.equal(h.document.getElementById("confirmButton").hidden,true);
  await h.handlers.confirmButtonclick();assert.equal(h.sent.length,0);
});
