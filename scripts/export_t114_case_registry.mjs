/** Emit deterministic offline case metadata; stdout contains no live identities. */
import {exportCaseRegistry} from '../assurance/t114_case_registry.mjs';
console.log(JSON.stringify(exportCaseRegistry()));
