const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../assets/app.js"),"utf8");
function harness(){
 const nodes=new Map();
 const document={hidden:false,createElement(){return {textContent:""}},addEventListener(){},getElementById(id){if(!nodes.has(id))nodes.set(id,{children:[],dataset:{},textContent:"",checked:false,getContext(){return null},prepend(){},addEventListener(){}});return nodes.get(id)}};
 const ctx=vm.createContext({document,window:{addEventListener(){}},Blob,console});
 vm.runInContext(source,ctx);return s=>vm.runInContext(s,ctx);
}
test("explicit activation and sleep precedence",()=>{
 const r=harness();
 assert.equal(r('solIntent("Hola Sol","waiting")'),"wake");
 assert.equal(r('solIntent("hace sol","waiting")'),"ignore");
 assert.equal(r('solIntent("avanza gracias sol","active")'),"sleep");
 assert.equal(r('solIntent("avanza","waiting")'),"ignore");
});
test("waiting does not retain PCM; active pre-roll bounded",()=>{
 const r=harness();
 r('collectActivePcm(new Float32Array(4096),48000,0.2)');
 assert.equal(r("pcmClip"),null);assert.equal(r("pcmLeadSamples"),0);
 r('solMode="active";for(let i=0;i<30;i++)collectActivePcm(new Float32Array(4096),48000,0)');
 assert.ok(r("pcmLeadSamples")<=21600);
});
test("WAV has correct PCM format and sample rate",async()=>{
 const r=harness();const blob=r('encodeWav([new Float32Array([-1,0,1])],48000)');
 const b=Buffer.from(await blob.arrayBuffer());
 assert.equal(blob.type,"audio/wav");assert.equal(b.toString("ascii",0,4),"RIFF");assert.equal(b.readUInt32LE(24),48000);assert.equal(b.readUInt16LE(22),1);assert.equal(b.readUInt32LE(40),6);assert.equal(b.readInt16LE(44),-32768);assert.equal(b.readInt16LE(48),32767);
});
test("oversized active clips are dropped and never sent",()=>{
 const r=harness();r('solMode="active";for(let i=0;i<100;i++)collectActivePcm(new Float32Array(4096),48000,0.1)');
 assert.equal(r("pcmClip.overflow"),true);assert.equal(r("pcmClip.blocks.length"),0);
});
