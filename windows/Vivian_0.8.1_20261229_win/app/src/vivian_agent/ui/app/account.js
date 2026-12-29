import {studio} from "./studio.js";
import {el,toast} from "./api.js";
import {$,icon} from "./desktop-icons.js";

let provider;
let local={name:"本地用户",handle:"",email:"",avatar:""};

// The authentication provider owns its session. Project files never receive credentials.
export function registerAccountProvider(adapter) {
  if(!["login","logout","current"].every(method=>typeof adapter?.[method]==="function"))
    throw new TypeError("需要 login、logout 和 current 方法");
  provider=adapter;
  return refreshAccount();
}
export function account(){return {...local};}
export function avatar(data=local){
  const pic=el("span","desk-avatar");
  if(data.avatar){
    const img=el("img");
    img.alt="";
    img.src=data.avatar;
    pic.append(img);
  }else pic.textContent=Array.from(data.name.trim())[0]?.toUpperCase()||"V";
  return pic;
}
export async function refreshAccount(){
  const result=await studio({action:"profile"});
  if(result.ok)local=result.profile;
  else toast(result.error,"error");
  const active=provider && await provider.current();
  const button=$("profile-button"),label=el("span","account-label");
  label.append(el("strong","desk-label",local.name),el("small",null,active?"已登录":"本地资料"));
  button.replaceChildren(avatar(),label,icon("down"));
  button.title=local.name;
  button.dataset.signed=String(!!active);
}
export async function authenticate(status){
  const report=message=>status?status.textContent=message:toast(message);
  if(!provider)return report("登录服务尚未接入。当前可使用本地资料。");
  try{
    if(await provider.current())await provider.logout();
    else await provider.login();
    await refreshAccount();
    report("账户状态已更新");
  }catch{report("无法更新登录状态，请检查账户服务。");}
}

export async function thumbnail(file){
  if(!file || !["image/jpeg","image/png","image/webp"].includes(file.type) || file.size>5*1024*1024)
    throw new Error("请选择不超过 5 MB 的 JPG、PNG 或 WebP 图片。");
  const image=await createImageBitmap(file);
  try{
    const side=Math.min(image.width,image.height);
    const c=el("canvas");
    c.width=c.height=160;
    const ctx=c.getContext("2d");
    ctx.fillStyle="#fff";
    ctx.fillRect(0,0,160,160);
    ctx.drawImage(image,(image.width-side)/2,(image.height-side)/2,side,side,0,0,160,160);
    return c.toDataURL("image/jpeg",.86);
  }finally{image.close();}
}
