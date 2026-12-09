const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../assets/app.js"),"utf8");
function harness(){
 const elements=new Map();
 const document={createElement(){return {textContent:""}},addEventListener(){},getElementById(id){if(!elements.has(id))elements.set(id,{children:[],dataset:{},textContent:"",getContext(){return null},prepend(){},addEventListener(){}});return elements.get(id)}};
 const ctx=vm.createContext({document,window:{addEventListener(){}}});
 vm.runInContext(source,ctx);return s=>vm.runInContext(s,ctx);
}
function event(id, extra={}){return JSON.stringify({tipo:"movimiento_prueba",simulacion:true,id_vehiculo:1,event_id:String(id),comando:"AVANZAR",codigo:1,id_comando:1,marca_temporal:"2026-12-08T12:00:00+00:00",...extra})}
test("only the newest ten unique movement events are retained",()=>{
 const run=harness();for(let i=0;i<12;i++)run("movementRecord("+event(i)+")");
 assert.equal(run("movementHistory.length"),10);assert.equal(run("movementHistory[0].id"),"11");assert.equal(run("movementHistory[9].id"),"2");
 run("movementRecord("+event(0)+")");assert.equal(run("movementHistory[0].id"),"11");
});
test("ignores other vehicles, nonmovement events and malformed simulations",()=>{
 const run=harness();for(const extra of [{id_vehiculo:2},{tipo:"pong"},{simulacion:false},{event_id:null},{codigo:"1"}])run("movementRecord("+event(1,extra)+")");
 assert.equal(run("movementHistory.length"),0);
});
test("keeps physical and simulated events distinct and code zero valid",()=>{
 const run=harness();run("movementRecord("+event(1)+")");run("movementRecord("+event(2,{tipo:"movimiento",simulacion:false,comando:"DETENER",codigo:0,id_comando:19})+")");
 assert.equal(run("movementHistory[0].simulated"),false);assert.equal(run("movementHistory[0].code"),0);assert.equal(run("movementHistory[1].simulated"),true);
 assert.equal(run('movementDate("invalid").time'),"—");
});

test("demo history requires matching simulation request and deduplicates",()=>{
 const run=harness();run('demoPreview={id:3,rid:"req"}');
 const extra={tipo:"demo_prueba_movimiento",id_demo:3,request_id:"req",demo:"Retroceso con paradas",confirmacion_fisica:false,estado_persistido:false};
 run("movementRecord("+event(1,extra)+")");run("movementRecord("+event(1,extra)+")");
 for(const bad of [{request_id:"other"},{id_demo:4},{simulacion:false},{confirmacion_fisica:true}])run("movementRecord("+event(2,{...extra,...bad})+")");
 assert.equal(run("movementHistory.length"),1);assert.equal(run("movementHistory[0].demoId"),3);assert.equal(run("movementHistory[0].simulated"),true);
});
