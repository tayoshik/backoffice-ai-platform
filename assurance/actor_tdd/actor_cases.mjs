/* T97 actor registry translated to English; only synthetic identities. */
export const departments=[
  'Human Resources','Labor Relations','Accounting','Finance',
  'Corporate Planning and Management Accounting','Investor Relations',
  'General Affairs','Procurement','Executive Secretariat','Legal',
  'Compliance and Risk Management','Internal Audit',
  'Information Systems','Business Process Improvement'
];
export const roles=['VIEWER','REGISTRAR','DEPARTMENT_MANAGER'];
export const operations=[
  'SELF_SESSION','OWN_CLEAN_CONTENT','FOREIGN_DIRECT_IDOR',
  'SCAN_PENDING_DIRECT','DELETED_RANGE','REVOKED_ACL_DIRECT',
  'FOREIGN_SEARCH_METADATA','SPOOFED_DEPARTMENT_HEADER','ANONYMOUS_CONTENT'
];
export const actors=departments.flatMap((department,i)=>roles.map((role,j)=>({
  actorId:'ACT-'+String(i*3+j+1).padStart(2,'0'),
  department,departmentId:i+1,role
})));
export const cases=actors.flatMap(a=>operations.map(caseKey=>({
  testId:'T97-'+a.actorId+'-'+caseKey,
  actorId:a.actorId,department:a.department,roleProvisional:a.role,
  ownDeptId:a.departmentId,foreignDeptId:a.departmentId%14+1,caseKey,
  realSutStatus:'NOT_EXECUTED',approvalStatus:'OPEN_NOT_APPROVED'
})));
