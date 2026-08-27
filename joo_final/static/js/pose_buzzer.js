import{FilesetResolver,PoseLandmarker}from"https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@latest/vision_bundle.mjs";
const MODEL="https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task";
const LS=11,RS=12,LW=15,RW=16;
export class PoseBuzzer{
 constructor(video,canvas,status,trigger){
  this.video=video;this.canvas=canvas;this.ctx=canvas.getContext("2d");this.status=status;this.trigger=trigger;
  this.landmarker=null;this.enabled=false;this.history=[];this.neutral=false;this.cooldown=0;this.lastTime=-1;
 }
 async initialize(){
  this.status("MediaPipe 불러오는 중");
  const vision=await FilesetResolver.forVisionTasks("https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@latest/wasm");
  this.landmarker=await PoseLandmarker.createFromOptions(vision,{baseOptions:{modelAssetPath:MODEL},runningMode:"VIDEO",
    numPoses:1,minPoseDetectionConfidence:.5,minPosePresenceConfidence:.5,minTrackingConfidence:.5});
  this.status("MediaPipe 준비 완료");requestAnimationFrame(()=>this.loop());
 }
 setEnabled(value){this.enabled=value;if(!value)this.history=[]}
 raised(p,margin=.08){
  const visible=x=>(x.visibility??1)>=.6;
  return visible(p[LS])&&visible(p[LW])&&p[LW].y<p[LS].y-margin ||
         visible(p[RS])&&visible(p[RW])&&p[RW].y<p[RS].y-margin;
 }
 stable(value){
  this.history.push(value);if(this.history.length>6)this.history.shift();
  if(!value)this.neutral=true;
  if(this.enabled&&this.neutral&&this.history.filter(Boolean).length>=4&&performance.now()>=this.cooldown){
   this.neutral=false;this.cooldown=performance.now()+1500;this.history=[];this.trigger();return true}
  return false;
 }
 draw(p){
  this.canvas.width=this.video.videoWidth;this.canvas.height=this.video.videoHeight;this.ctx.clearRect(0,0,this.canvas.width,this.canvas.height);
  [LS,RS,LW,RW].forEach(i=>{this.ctx.beginPath();this.ctx.arc(p[i].x*this.canvas.width,p[i].y*this.canvas.height,7,0,Math.PI*2);this.ctx.fillStyle="#00ff88";this.ctx.fill()});
 }
 loop(){
  if(this.landmarker&&this.video.readyState>=2&&this.video.currentTime!==this.lastTime){
   this.lastTime=this.video.currentTime;const result=this.landmarker.detectForVideo(this.video,performance.now());
   if(result.landmarks.length){const p=result.landmarks[0];this.draw(p);const r=this.raised(p);const t=this.stable(r);this.status(t?"BUZZ 전송":r?"손 들기 감지":"중립 자세")}
   else{this.ctx.clearRect(0,0,this.canvas.width,this.canvas.height);this.stable(false);this.status("사람을 찾지 못함")}
  }requestAnimationFrame(()=>this.loop());
 }
}
