import{PoseBuzzer}from"./pose_buzzer.js";
import{SpeechAnswer}from"./speech.js";
import{WebRTCManager}from"./webrtc.js";

const socket=io();
const $=s=>document.querySelector(s);
const e={connection:$("#connection"),joinPanel:$("#joinPanel"),gamePanel:$("#gamePanel"),
 roomCode:$("#roomCode"),nickname:$("#nickname"),roomLabel:$("#roomLabel"),roundLabel:$("#roundLabel"),
 question:$("#question"),status:$("#status"),start:$("#startGame"),manual:$("#manualBuzz"),
 voice:$("#voiceAnswer"),answerPanel:$("#answerPanel"),answer:$("#answerInput"),submit:$("#submitAnswer"),
 result:$("#result"),scoreboard:$("#scoreboard"),local:$("#localVideo"),canvas:$("#poseCanvas"),
 poseStatus:$("#poseStatus"),grid:$("#videoGrid")};

let selfId=null,room=null,roundId=null,buzzerOpen=false,answerOwner=false,pose=null,currentStatus="LOBBY";
const rtc=new WebRTCManager(socket,e.local,e.grid);
const speech=new SpeechAnswer(msg=>e.status.textContent=msg);

function renderPlayers(players,status=currentStatus){
 currentStatus=status||currentStatus;
 e.scoreboard.innerHTML="";
 for(const p of players){
  const li=document.createElement("li");
  li.textContent=`${p.nickname}: ${p.score}점${p.is_host?" (방장)":""}`;
  e.scoreboard.append(li);
 }
 const me=players.find(p=>p.sid===selfId);
 const canStart=Boolean(me?.is_host)&&currentStatus==="LOBBY";
 e.start.classList.toggle("hidden",!canStart);
 e.start.disabled=players.length<2;
}

function resetRoundControls(){
 buzzerOpen=false;answerOwner=false;roundId=null;
 e.manual.disabled=true;e.voice.disabled=true;e.answerPanel.classList.add("hidden");
 pose?.setEnabled(false);
}

function buzz(){
 if(!buzzerOpen||!roundId)return;
 socket.emit("buzzer_press",{round_id:roundId,client_detected_ms:performance.now()});
 e.manual.disabled=true;pose?.setEnabled(false);
}

async function joined(data){
 selfId=data.self_id;room=data.room_code;currentStatus=data.status;
 e.joinPanel.classList.add("hidden");e.gamePanel.classList.remove("hidden");
 e.roomLabel.textContent=`방 ${room}`;renderPlayers(data.players,data.status);
 try{
  await rtc.startMedia();
  pose=new PoseBuzzer(e.local,e.canvas,msg=>e.poseStatus.textContent=msg,buzz);
  await pose.initialize();
 }catch(err){
  e.status.textContent=`카메라/모션 시작 실패: ${err.message}`;
  e.poseStatus.textContent="카메라 확인 필요";
 }
}

socket.on("connect",()=>e.connection.textContent=`서버 연결됨: ${socket.id}`);
socket.on("connected",({self_id})=>selfId=self_id);
socket.on("disconnect",()=>e.connection.textContent="서버 연결 끊김");

$("#createRoom").onclick=()=>socket.emit("create_room",{room_code:e.roomCode.value,nickname:e.nickname.value});
$("#joinRoom").onclick=()=>socket.emit("join_room",{room_code:e.roomCode.value,nickname:e.nickname.value});
e.start.onclick=()=>socket.emit("start_game",{});
e.manual.onclick=buzz;
e.voice.onclick=async()=>{
 if(!answerOwner)return;
 try{
  const list=await speech.listen();
  e.answer.value=list[0]||"";
  e.status.textContent=`인식: ${e.answer.value}`;
 }catch(err){
  e.status.textContent=`${err.message}. 직접 입력하세요`;
  e.answer.focus();
 }
};
e.submit.onclick=()=>{
 if(!answerOwner||!roundId)return;
 socket.emit("submit_answer",{round_id:roundId,raw_answer:e.answer.value});
 e.submit.disabled=true;e.voice.disabled=true;
};

socket.on("room_joined",joined);
socket.on("room_state",data=>renderPlayers(data.players,data.status));

socket.on("round_started",data=>{
 currentStatus=data.status;
 roundId=data.round_id;
 buzzerOpen=true;
 answerOwner=false;

 e.roundLabel.textContent=`${data.round_number}/${data.total_rounds} 라운드`;
 e.question.textContent=data.question;

 e.status.innerHTML=`
    <div>손을 들거나 수동 버저를 누르세요.</div>
    <div class="buzzer-time-info">
        아무도 버저를 누르지 않으면 30초 후 다음 라운드로 넘어가고,
        버저를 누른 후 10초 뒤 입력값이 없으면 오답 처리 됩니다.
    </div>
 `;

 e.result.classList.add("hidden");
 e.answerPanel.classList.add("hidden");
 e.answer.value="";
 e.submit.disabled=false;
 e.voice.disabled=true;
 e.manual.disabled=false;

 renderPlayers(data.players,data.status);
 pose?.setEnabled(true);
});

socket.on("buzzer_locked",data=>{
 currentStatus=data.status;buzzerOpen=false;answerOwner=data.winner_id===selfId;
 e.manual.disabled=true;pose?.setEnabled(false);
 e.status.textContent=`${data.nickname} 참가자가 발언권을 얻었습니다.`;
 e.answerPanel.classList.toggle("hidden",!answerOwner);
 e.voice.disabled=!answerOwner;
 if(answerOwner)e.answer.focus();
 renderPlayers(data.players,data.status);
});

socket.on("answer_result", data => {
  currentStatus = data.status;
  answerOwner = false;

  e.answerPanel.classList.add("hidden");
  e.voice.disabled = true;
  e.submit.disabled = false;

  const label = {
    CORRECT: "정답",
    REVIEW: "검토 필요",
    INCORRECT: "오답"
  }[data.verdict] || data.verdict;

  // -------------------------
  // 정답
  // 또는 모든 참가자가 오답
  // → 이번 라운드 종료
  // -------------------------
  if (data.round_finished) {
    buzzerOpen = false;
    e.manual.disabled = true;
    pose?.setEnabled(false);

    e.result.innerHTML = `
      <strong>${label}</strong>
      <p>정답: ${data.main_answer}</p>
      <p>유사도: ${data.similarity_score}</p>
      <p>${data.explanation || ""}</p>
      <p>3초 뒤 다음 라운드</p>
    `;

    e.result.classList.remove("hidden");
  }

  // -------------------------
  // 한 명만 오답
  // → 현재 문제 유지
  // → 다른 참가자가 BUZZ 가능
  // -------------------------
  else if (data.can_continue_buzzing) {
    buzzerOpen = true;
    e.manual.disabled = false;
    pose?.setEnabled(true);

    e.result.innerHTML = `
      <strong>${label}</strong>
      <p>아직 정답자가 없습니다.</p>
      <p>다른 참가자가 버저를 누를 수 있습니다.</p>
    `;

    e.result.classList.remove("hidden");

    e.status.textContent =
      "오답입니다. 다른 참가자가 버저를 누르세요.";
  }

  renderPlayers(data.players, data.status);
});

socket.on("solo_victory",data=>{
 currentStatus="GAME_END";resetRoundControls();
 e.roundLabel.textContent="자동 승리";
 e.question.textContent=`${data.nickname} 참가자 승리!`;
 e.status.textContent="다른 참가자가 모두 나가 3초 뒤 대기실로 돌아갑니다.";
 e.result.innerHTML=`<strong>${data.nickname} 참가자가 자동 승리했습니다.</strong>`;
 e.result.classList.remove("hidden");
 renderPlayers(data.players,"GAME_END");
});

socket.on("lobby_reset",data=>{
 currentStatus="LOBBY";resetRoundControls();
 e.roundLabel.textContent="대기실";
 e.question.textContent="새 참가자를 기다리세요.";
 e.status.textContent="2명 이상 참가하면 방장이 게임을 시작할 수 있습니다.";
 e.result.classList.add("hidden");e.answer.value="";
 renderPlayers(data.players,"LOBBY");
});

socket.on("game_finished",data=>{
 currentStatus="GAME_END";resetRoundControls();
 e.roundLabel.textContent="게임 종료";e.question.textContent="최종 결과";
 renderPlayers(data.ranking,"GAME_END");
});

socket.on("server_error",({code,message})=>{
 e.status.textContent=`${message} (${code})`;
 if(!room)alert(`${message}\n${code}`);
});
