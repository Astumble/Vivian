// 新建房间、任务及席位表单共用同一个提交锁。这里只做前置反馈，权限仍由服务判断。
import {el} from "./api.js";

const $=key=>document.getElementById("hv-"+key);
const fields=()=>[...$("fields").querySelectorAll("[name]")];

function invalid(field,message){
  $("validation").textContent=message;
  field.setAttribute("aria-invalid","true");
  field.setAttribute("aria-describedby","hv-validation");
  field.focus();
  return false;
}

function validate(field){
  const value=field.value.trim();
  if(field.required&&!value)return invalid(field,"这项内容不能为空。");
  if(field.name==="members"){
    const roster=value.split(/[,，]/).map(s=>s.trim());
    if(roster.length>6)return invalid(field,"新房间最多可设 6 个初始席位。");
    if(roster.some(s=>!s||[...s].length>40))return invalid(field,"席位名称需为 1 至 40 个字，请检查逗号位置。");
    if(new Set(roster).size!==roster.length)return invalid(field,"初始席位名称不能重复。");
  }
  if(field.name==="budget"&&(!/^\d+$/.test(value)||Number(value)<1||Number(value)>30)){
    return invalid(field,"调用次数需为 1 至 30 的整数。");
  }
  return true;
}

function fieldFor([key,caption,choices,initial]){
  const label=el("label",null,caption);
  const field=el(choices?"select":["goal","content"].includes(key)?"textarea":"input");
  if(choices)for(const [id,value] of Object.entries(choices))field.add(new Option(value,id));
  else{
    field.required=!["candidates","name"].includes(key);
    field.maxLength=key==="goal"?500:key==="content"?4000:120;
    if(key==="budget")field.inputMode="numeric";
  }
  if(initial!=null)field.value=initial;
  field.name=key;
  field.oninput=()=>{
    field.removeAttribute("aria-invalid");
    field.removeAttribute("aria-describedby");
    $("validation").textContent="";
  };
  label.append(field);
  return label;
}

export function form(title,items,submit){
  const dialog=$("dialog"),form=$("form"),confirm=form.querySelector(".primary");
  if(dialog.open)return;
  $("validation").textContent="";
  $("heading").textContent=title;
  $("fields").replaceChildren(...items.map(fieldFor));
  form.noValidate=true;
  form.onsubmit=async event=>{
    event.preventDefault();
    if(!dialog.open||confirm.disabled||!fields().every(validate))return;
    const data=Object.fromEntries(new FormData(form));
    const lock=busy=>{
      for(const field of form.elements)field.disabled=busy;
      form.setAttribute("aria-busy",String(busy));
      confirm.textContent=busy?"提交中…":"确定";
    };
    lock(true);
    try{
      if(await submit(data))dialog.close();
    }finally{
      lock(false);
      if(dialog.open)confirm.focus();
    }
  };
  dialog.oncancel=event=>{if(confirm.disabled)event.preventDefault();};
  dialog.showModal();
  fields()[0]?.focus();
}
