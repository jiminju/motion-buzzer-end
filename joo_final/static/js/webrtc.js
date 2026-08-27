export class WebRTCManager{
 constructor(socket,localVideo,grid){
  this.socket=socket;this.localVideo=localVideo;this.grid=grid;this.stream=null;this.peers=new Map();
  this.config={iceServers:[{urls:"stun:stun.l.google.com:19302"}]};this.bind();
 }
 async startMedia(){
  if(this.stream)return this.stream;
  if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia){
   throw new Error("카메라 사용 불가: localhost 또는 HTTPS 주소로 접속하세요.");
  }
  this.stream=await navigator.mediaDevices.getUserMedia({
   video:{width:{ideal:640},height:{ideal:480}},
   audio:false
  });
  this.localVideo.srcObject=this.stream;
  await this.localVideo.play().catch(()=>{});
  return this.stream;
 }
 bind(){
  this.socket.on("peer_joined",async({peer_id:id})=>this.createPeer(id,true));
  this.socket.on("webrtc_offer",async({from_id:id,sdp})=>{
   const pc=await this.createPeer(id,false);await pc.setRemoteDescription(sdp);
   const answer=await pc.createAnswer();await pc.setLocalDescription(answer);
   this.socket.emit("webrtc_answer",{target_id:id,sdp:answer});
  });
  this.socket.on("webrtc_answer",async({from_id:id,sdp})=>{const pc=this.peers.get(id);if(pc)await pc.setRemoteDescription(sdp)});
  this.socket.on("ice_candidate",async({from_id:id,candidate})=>{const pc=this.peers.get(id);if(pc&&candidate)try{await pc.addIceCandidate(candidate)}catch(e){console.error(e)}});
  this.socket.on("peer_left",({peer_id:id})=>this.remove(id));
 }
 async createPeer(id,initiator){
  if(this.peers.has(id))return this.peers.get(id);
  if(!this.stream)await this.startMedia();
  const pc=new RTCPeerConnection(this.config);this.peers.set(id,pc);
  this.stream.getTracks().forEach(t=>pc.addTrack(t,this.stream));
  pc.onicecandidate=e=>{if(e.candidate)this.socket.emit("ice_candidate",{target_id:id,candidate:e.candidate})};
  pc.ontrack=e=>this.video(id).srcObject=e.streams[0];
  pc.onconnectionstatechange=()=>{if(["failed","closed"].includes(pc.connectionState))this.remove(id)};
  if(initiator){const offer=await pc.createOffer();await pc.setLocalDescription(offer);this.socket.emit("webrtc_offer",{target_id:id,sdp:offer})}
  return pc;
 }
 video(id){
  let card=document.querySelector(`[data-card="${id}"]`);
  if(!card){card=document.createElement("article");card.className="video-card";card.dataset.card=id;
   const video=document.createElement("video");video.autoplay=true;video.playsInline=true;
   const label=document.createElement("span");label.textContent="참가자";card.append(video,label);this.grid.append(card)}
  return card.querySelector("video");
 }
 remove(id){const pc=this.peers.get(id);if(pc)pc.close();this.peers.delete(id);document.querySelector(`[data-card="${id}"]`)?.remove()}
}
