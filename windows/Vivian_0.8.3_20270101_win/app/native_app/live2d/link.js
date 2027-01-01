// Broker exactly one private transferable channel per stage pair.
const clients = new Map();
onconnect = ({ports:[port]}) => {
  port.onmessage = ({data:view}) => {
    if(view!=="pet" && view!=="panel")return;
    clients.get(view)?.close();
    clients.set(view,port);
    if(clients.size!==2)return;
    const {port1,port2}=new MessageChannel();
    clients.get("panel").postMessage("connect",[port1]);
    clients.get("pet").postMessage("connect",[port2]);
  };
};
