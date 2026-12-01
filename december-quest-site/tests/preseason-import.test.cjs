const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const html = readFileSync(path.join(__dirname, '../index.html'), 'utf8');
const engine = html.slice(html.indexOf('(function (root, factory)'), html.indexOf('</script>', html.indexOf('(function (root, factory)')));
const validation = html.slice(html.indexOf('function numeric('), html.indexOf('function save()'));
const importer = html.slice(html.indexOf('const preseasonKey='), html.indexOf('async function importJson'));
const day = '2026-12-01';
function sample(){
  return {version:1, settings:{stake:999}, teams:[], tours:{[day]:{date:day,state:'draft',mode:'pass',legs:[]}},
    intel:{cards:{'fixture-one':{fixtureId:'fixture-one',notes:'first'}}}};
}
function session(store){
  const ctx = vm.createContext({window:{}, localStorage:store,
    navigator:{locks:{request:(_name,callback)=>callback()}}});
  vm.runInContext(engine+'\nconst E=window.SEQ;\n'+validation+importer,ctx);
  return ctx;
}
test('atomic partial import, idempotence, conflicts and sealed records',async()=>{
  const values=new Map([['other-journal','original settings']]);
  let fail=false;
  const store={getItem:k=>values.get(k)??null,setItem:(k,v)=>{
    if(fail)throw Error('quota'); values.set(k,v);
  }};
  const ctx=session(store), original=sample();
  assert.equal(await ctx.importPreseason(original),1);
  const initial=values.get('sefirot_preseason_cards_v1');
  const reopened=session(store);
  assert.equal(await reopened.importPreseason(original),0);
  const conflict=sample();
  conflict.intel.cards={'fixture-new':{},'fixture-one':{notes:'edited'}};
  await assert.rejects(reopened.importPreseason(conflict),/Конфликт/);
  const wrong=sample();wrong.tours[day].date='2026-12-02';
  await assert.rejects(reopened.importPreseason(wrong),/дата/);
  const otherDay=sample();
  otherDay.tours={'2026-12-02':{...otherDay.tours[day],date:'2026-12-02'}};
  await assert.rejects(reopened.importPreseason(otherDay),/Конфликт/);
  const next=sample();next.intel.cards={'fixture-new':{state:'sealed',sealedAt:'2026-12-01T08:00:00Z',snapshot:'fixed'}};
  fail=true;await assert.rejects(reopened.importPreseason(next),/quota/);
  assert.equal(values.get('sefirot_preseason_cards_v1'),initial);
  fail=false;assert.equal(await reopened.importPreseason(next),1);
  next.intel.cards['fixture-new'].snapshot='altered';
  await assert.rejects(reopened.importPreseason(next),/Конфликт/);
  assert.equal(values.get('other-journal'),'original settings');
  for(const existing of [{tours:{[day]:{state:'closed'}}},{intel:{cards:{id:{state:'sealed'}}}}]){
    assert.throws(()=>ctx.guardRestore(existing,{tours:{},intel:{cards:{}}}),/зафиксированной/);
  }
});
