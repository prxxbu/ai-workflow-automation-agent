const casesEl=document.querySelector("#case-list"),selectedEl=document.querySelector("#selected");
const resultEl=document.querySelector("#result"),instruction=document.querySelector("#instruction");
const prepareButton=document.querySelector("#prepare"),reviewButton=document.querySelector("#review");
let cases=[],selected=null,busy=false;
const el=(tag,cls,text)=>{const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;};
const title=s=>s.replaceAll("_"," ").replace(/^./,x=>x.toUpperCase());
async function api(path,body){
  const response=await fetch(path,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  if(!response.ok){let detail;try{detail=(await response.json()).detail;}catch(_){}throw new Error(typeof detail==="string"?detail:"Request failed");}
  return response.json();
}
function select(record){
  selected=record;renderCases();selectedEl.replaceChildren(el("span","case-id",record.case_id),el("strong","",record.description));
  const detail=record.kind==="expense"?"SGD "+(record.amount_cents/100).toFixed(2)+" · Receipt: "+(record.has_receipt?"present":"missing"):title(record.category)+" · "+title(record.priority)+" priority";
  selectedEl.append(el("p","",detail));resultEl.replaceChildren();
  prepareButton.disabled=reviewButton.disabled=false;
}
function renderCases(){
  casesEl.replaceChildren();
  cases.forEach(record=>{
    const button=el("button","case"+(selected?.case_id===record.case_id?" selected":""));
    button.type="button";button.disabled=busy;button.append(el("span","case-id",record.case_id),el("span","case-title",record.description),
      el("span","case-details",record.kind==="expense"?"SGD "+(record.amount_cents/100).toFixed(2):title(record.category)));
    button.addEventListener("click",()=>select(record));casesEl.append(button);
  });
}
async function refreshQueue(){
  const [proposals,tasks]=await Promise.all([api("/api/proposals"),api("/api/tasks")]);
  document.querySelector("#pending-count").textContent=proposals.filter(x=>x.status==="pending").length;
  document.querySelector("#task-count").textContent=tasks.length;
  const queue=document.querySelector("#queue-list");queue.replaceChildren();
  if(!proposals.length)queue.append(el("p","empty","No proposals yet."));
  for(const prop of proposals){
    const card=el("article","queue-item");
    card.append(el("span","case-id",prop.case_id),el("h3","",title(prop.action)),el("p","",prop.reason),el("span","status "+prop.status,title(prop.status)));
    if(prop.status==="pending"){
      const buttons=el("div","queue-actions");
      for(const choice of ["approve","reject"]){
        const b=el("button",choice==="reject"?"secondary":"",choice==="approve"?"Approve task":"Reject");
        b.type="button";
        b.addEventListener("click",async()=>{
          if(!window.confirm(choice==="approve"?"Create this simulated task?":"Reject this proposal?"))return;
          Array.from(buttons.children).forEach(x=>x.disabled=true);
          try{await api("/api/proposals/"+encodeURIComponent(prop.id)+"/decision",{decision:choice});await refreshQueue();}
          catch(error){card.append(el("p","note",error.message));Array.from(buttons.children).forEach(x=>x.disabled=false);}
        });buttons.append(b);
      }card.append(buttons);
    }queue.append(card);
  }
  const taskList=document.querySelector("#task-list");taskList.replaceChildren();
  if(!tasks.length)taskList.append(el("p","empty","Approved simulated tasks appear here."));
  for(const task of tasks){const card=el("article","queue-item");card.append(el("span","case-id",task.case_id),el("h3","",title(task.action)),el("p","","Task recorded in SQLite."));taskList.append(card);}
}
async function run(prepare){
  if(!selected||busy||!instruction.value.trim())return;
  busy=true;prepareButton.disabled=reviewButton.disabled=true;renderCases();resultEl.replaceChildren(el("p","empty","Agent is processing the request…"));
  try{
    const data=await api("/api/agent/run",{case_id:selected.case_id,instruction:instruction.value,prepare});
    const result=el("div","result");result.append(el("h3","",title(data.recommendation.action)),el("p","",data.recommendation.reason),
      el("p","mode",data.mode==="llm"?"Policy-validated LLM tool workflow":"Deterministic demo tool workflow"));
    if(data.proposal)result.append(el("p","note","Proposal status: "+data.proposal.status+". Review it in the approval queue."));
    if(data.model_summary)result.append(el("p","mode","Model summary (verify against policy): "+data.model_summary));
    const trace=el("div","trace");trace.append(el("h3","","Tool execution trace"));
    for(const [index,step] of data.trace.entries()){
      const details=el("details","step");details.append(el("summary","",(index+1)+". "+step.tool),el("pre","",JSON.stringify(step.result,null,2)));trace.append(details);
    }
    resultEl.replaceChildren(result,trace);await refreshQueue();
  }catch(error){resultEl.replaceChildren(el("p","note",error.message));}
  finally{busy=false;prepareButton.disabled=reviewButton.disabled=false;renderCases();}
}
document.querySelector("#run-form").addEventListener("submit",e=>{e.preventDefault();run(true);});
reviewButton.addEventListener("click",()=>run(false));
(async()=>{try{
  const [health,records]=await Promise.all([api("/health"),api("/api/cases")]);cases=records;
  document.querySelector("#mode").textContent=health.mode==="llm"?"● Local LLM mode":"● Offline demo";
  document.querySelector("#case-count").textContent=cases.length;renderCases();await refreshQueue();
}catch(error){document.querySelector("#mode").textContent="Service unavailable";resultEl.append(el("p","note",error.message));}})();
