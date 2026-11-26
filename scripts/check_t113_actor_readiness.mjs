/** T113 offline design grid check; JSON printed for evidence retention. */
import {auditActorDesign} from '../assurance/t113_actor_readiness.mjs';
try {
  console.log(JSON.stringify(auditActorDesign(),null,2));
} catch (e) {
  console.error(String(e));
  process.exitCode = 2;
}
