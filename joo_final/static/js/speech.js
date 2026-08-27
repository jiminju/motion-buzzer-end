export class SpeechAnswer{
 constructor(status){this.status=status;this.SR=window.SpeechRecognition||window.webkitSpeechRecognition}
 supported(){return Boolean(this.SR)}
 listen(){return new Promise((resolve,reject)=>{
   if(!this.SR){reject(new Error("음성 인식 미지원"));return}
   const r=new this.SR();r.lang="ko-KR";r.continuous=false;r.interimResults=false;r.maxAlternatives=3;
   r.onstart=()=>this.status("말씀하세요.");
   r.onerror=e=>reject(new Error(`음성 인식 오류: ${e.error}`));
   r.onnomatch=()=>reject(new Error("음성을 인식하지 못했습니다."));
   r.onresult=e=>resolve(Array.from(e.results[0]).map(x=>x.transcript));
   try{r.start()}catch(e){reject(e)}
 })}
}
