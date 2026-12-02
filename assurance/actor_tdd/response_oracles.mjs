/* T97 fail-closed denial oracle; final error response schema is ST-OPEN. */
import assert from 'node:assert/strict';
const protectedKeys=new Set(['content','body','data','rawtext','summary','snippet','snippets','downloadurl','signedurl','sourceversion','documentid','documents']);
export function assertDeniedHasNoProtectedData(value){
  function inspect(x,p='$'){
    if(typeof x==='string'){
      assert.ok(!x.includes('SYNTHETIC-LEAK'),'synthetic leak at '+p);
    }else if(Array.isArray(x)){
      x.forEach((v,i)=>inspect(v,p+'['+i+']'));
    }else if(x!==null&&typeof x==='object'){
      for(const [k,v] of Object.entries(x)){
        assert.ok(!protectedKeys.has(k.toLowerCase()),'protected key at '+p+'.'+k);
        inspect(v,p+'.'+k);
      }
    }
  }
  inspect(value);
}
