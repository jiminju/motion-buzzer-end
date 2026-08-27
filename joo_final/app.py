import json
import re
from pathlib import Path

from flask import Flask, render_template, request
from flask_socketio import SocketIO, emit, join_room

from config import Config
from server.answer_judge import judge_answer
from server.game_manager import (
    GameManager,
    GameStatus,
    QUESTION_TIME_LIMIT,
    ANSWER_TIME_LIMIT,
)


# =========================================================
# 기본 설정
# =========================================================

BASE = Path(__file__).resolve().parent

app = Flask(__name__)
app.config.from_object(Config)

socketio = SocketIO(
    app,
    cors_allowed_origins="*",
    async_mode="threading",
)

manager = GameManager(
    app.config["MAX_PLAYERS"],
    app.config["TOTAL_ROUNDS"],
)


# =========================================================
# 문제 로드
# =========================================================

def load_questions():
    path = BASE / "data" / "questions.json"

    if not path.exists():
        raise ValueError("NO_QUESTIONS")

    try:
        data = json.loads(
            path.read_text(encoding="utf-8")
        )
    except json.JSONDecodeError:
        raise ValueError("INVALID_QUESTIONS_JSON")

    # =====================================================
    # questions.json 구조
    #
    # {
    #     "quiz_title": "...",
    #     "version": "1.0",
    #     "questions": [...]
    # }
    # =====================================================

    if not isinstance(data, dict):
        raise ValueError("INVALID_QUESTIONS_FORMAT")

    questions = data.get("questions")

    if not isinstance(questions, list):
        raise ValueError("INVALID_QUESTIONS_FORMAT")

    if not questions:
        raise ValueError("NO_QUESTIONS")

    return questions


# =========================================================
# 입력값 정리
# =========================================================

def clean_code(value):
    code = re.sub(
        r"[^A-Z0-9]",
        "",
        str(value or "").upper(),
    )

    if not 4 <= len(code) <= 8:
        raise ValueError("ROOM_CODE_LENGTH")

    return code


def clean_name(value):
    name = str(value or "").strip()

    if not 2 <= len(name) <= 12:
        raise ValueError("NICKNAME_LENGTH")

    return name


# =========================================================
# 방 상태 데이터
# =========================================================

def room_payload(room):
    payload = {
        "room_code": room.code,
        "status": room.status.value,
        "players": room.public_players(),

        "round_number": room.round_number,

        "total_rounds": (
            len(room.questions)
            if room.questions
            else room.total_rounds
        ),

        "round_id": room.round_id,

        # =================================================
        # 시간 제한 정보
        # =================================================

        "question_time_limit": QUESTION_TIME_LIMIT,
        "answer_time_limit": ANSWER_TIME_LIMIT,

        "question_started_at":
            room.question_started_at,

        "buzzer_received_at":
            room.buzzer_received_at,

        "buzzer_winner_id":
            room.buzzer_winner_sid,
    }

    return payload


# =========================================================
# 에러 전송
# =========================================================

def error(code, message):
    emit(
        "server_error",
        {
            "code": code,
            "message": message,
        },
    )


# =========================================================
# 방 상태 전체 방송
# =========================================================

def broadcast_state(room):
    socketio.emit(
        "room_state",
        room_payload(room),
        to=room.code,
    )


# =========================================================
# 라운드 시작 / 게임 종료 방송
# =========================================================

def broadcast_round(room):

    # =====================================================
    # 게임 종료
    # =====================================================

    if room.status == GameStatus.GAME_END:

        socketio.emit(
            "game_finished",
            {
                **room_payload(room),
                "ranking": room.public_players(),
            },
            to=room.code,
        )

        return

    # =====================================================
    # 다음 문제 시작
    # =====================================================

    socketio.emit(
        "round_started",
        {
            **room_payload(room),

            "question":
                room.current_question["question"],

            # =================================================
            # 클라이언트에서 카운트다운을 만들 때 사용
            # =================================================

            "question_time_limit":
                QUESTION_TIME_LIMIT,

            "question_started_at":
                room.question_started_at,
        },
        to=room.code,
    )

    # =====================================================
    # 서버에서 30초 후 실제 시간 초과 처리
    # =====================================================

    socketio.start_background_task(
        delayed_question_timeout,
        room.code,
        room.round_id,
    )


# =========================================================
# 문제 30초 타이머
# =========================================================

def delayed_question_timeout(
    code,
    round_id,
):

    # 정확한 30초 대기
    socketio.sleep(
        QUESTION_TIME_LIMIT
    )

    try:

        room, timed_out = (
            manager.timeout_question(
                code,
                round_id,
            )
        )

    except ValueError:
        return

    if not timed_out:
        return

    # =====================================================
    # 문제 시간 초과 방송
    # =====================================================

    socketio.emit(
        "question_timeout",
        {
            **room_payload(room),

            "round_id":
                round_id,

            "message":
                "시간이 초과되었습니다.",

            "main_answer":
                room.current_question.get(
                    "main_answer",
                    room.current_question.get(
                        "answer",
                        "",
                    ),
                ),

            "explanation":
                room.current_question.get(
                    "explanation",
                    room.current_question.get(
                        "description",
                        "",
                    ),
                ),
        },
        to=room.code,
    )

    # =====================================================
    # 3초 후 다음 문제
    # =====================================================

    socketio.start_background_task(
        delayed_next,
        room.code,
    )


# =========================================================
# 답변 10초 타이머
# =========================================================

def delayed_answer_timeout(
    code,
    sid,
    round_id,
):

    socketio.sleep(
        ANSWER_TIME_LIMIT
    )

    try:

        room, timed_out = (
            manager.timeout_answer(
                code,
                sid,
                round_id,
            )
        )

    except ValueError:
        return

    if not timed_out:
        return

    # =====================================================
    # 시간 초과한 플레이어
    # =====================================================

    player = room.players.get(sid)

    if not player:
        return

    # =====================================================
    # 모든 사람 오답 여부
    # =====================================================

    round_finished = (
        room.status
        == GameStatus.RESULT
    )

    can_continue_buzzing = (
        room.status
        == GameStatus.BUZZ_OPEN
    )

    # =====================================================
    # 답변 시간 초과 방송
    # =====================================================

    socketio.emit(
        "answer_result",
        {
            **room_payload(room),

            "nickname":
                player.nickname,

            "verdict":
                "TIMEOUT",

            "reason":
                "답변 시간이 초과되었습니다.",

            "similarity_score":
                0,

            "normalized_input":
                "",

            "main_answer":
                room.current_question.get(
                    "main_answer",
                    room.current_question.get(
                        "answer",
                        "",
                    ),
                ),

            "explanation":
                room.current_question.get(
                    "explanation",
                    room.current_question.get(
                        "description",
                        "",
                    ),
                ),

            "correct":
                False,

            "review_or_better":
                False,

            "round_finished":
                round_finished,

            "can_continue_buzzing":
                can_continue_buzzing,

            "all_failed":
                round_finished,
        },
        to=room.code,
    )

    # =====================================================
    # 모든 사람이 오답했다면 3초 후 다음 문제
    # =====================================================

    if round_finished:

        socketio.start_background_task(
            delayed_next,
            room.code,
        )

    else:

        # 아직 버저 가능한 사람이 있으므로
        # 현재 상태를 다시 알려줌
        broadcast_state(room)


# =========================================================
# 결과 후 다음 라운드
# =========================================================

def delayed_next(code):

    socketio.sleep(3)

    try:
        room = manager.advance_after_result(code)
    except ValueError:
        return

    broadcast_round(room)


# =========================================================
# 게임 종료 후 대기실 복귀
# =========================================================

def delayed_lobby_reset(code):

    socketio.sleep(3)

    try:
        room = manager.reset_to_lobby(code)
    except ValueError:
        return

    socketio.emit(
        "lobby_reset",
        room_payload(room),
        to=code,
    )


# =========================================================
# HTTP
# =========================================================

@app.get("/")
def index():
    return render_template("index.html")


@app.get("/health")
def health():
    return {
        "status": "ok"
    }


# =========================================================
# Socket.IO 연결
# =========================================================

@socketio.on("connect")
def connect():

    emit(
        "connected",
        {
            "self_id": request.sid
        },
    )


# =========================================================
# 방 생성
# =========================================================

@socketio.on("create_room")
def create(data):

    try:

        code = clean_code(
            data.get("room_code")
        )

        name = clean_name(
            data.get("nickname")
        )

        room = manager.create_room(
            code,
            request.sid,
            name,
        )

        join_room(code)

        emit(
            "room_joined",
            {
                **room_payload(room),
                "self_id": request.sid,
            },
        )

        broadcast_state(room)

    except ValueError as exc:

        messages = {

            "ROOM_ALREADY_EXISTS":
                "이미 존재하는 방입니다.",

            "ROOM_CODE_LENGTH":
                "방 코드는 4~8자리로 입력하세요.",

            "NICKNAME_LENGTH":
                "닉네임은 2~12글자로 입력하세요.",
        }

        error(
            str(exc),
            messages.get(
                str(exc),
                "방 생성 정보를 확인하세요.",
            ),
        )


# =========================================================
# 방 참가
# =========================================================

@socketio.on("join_room")
def join(data):

    try:

        code = clean_code(
            data.get("room_code")
        )

        name = clean_name(
            data.get("nickname")
        )

        room = manager.join_room(
            code,
            request.sid,
            name,
        )

        join_room(code)

        emit(
            "room_joined",
            {
                **room_payload(room),
                "self_id": request.sid,
            },
        )

        emit(
            "peer_joined",
            {
                "peer_id": request.sid,
                "nickname": name,
            },
            to=code,
            include_self=False,
        )

        broadcast_state(room)

    except ValueError as exc:

        messages = {

            "ROOM_NOT_FOUND":
                "존재하지 않는 방입니다.",

            "ROOM_FULL":
                "방이 가득 찼습니다.",

            "NICKNAME_ALREADY_USED":
                "이미 사용 중인 닉네임입니다.",

            "GAME_ALREADY_STARTED":
                "이미 시작한 게임입니다.",

            "ROOM_CODE_LENGTH":
                "방 코드는 4~8자리로 입력하세요.",

            "NICKNAME_LENGTH":
                "닉네임은 2~12글자로 입력하세요.",
        }

        error(
            str(exc),
            messages.get(
                str(exc),
                "입장 정보를 확인하세요.",
            ),
        )


# =========================================================
# 게임 시작
# =========================================================

@socketio.on("start_game")
def start(_data):

    room = manager.room_for_sid(
        request.sid
    )

    if not room:

        return error(
            "NOT_IN_ROOM",
            "먼저 방에 입장하세요.",
        )

    try:

        questions = load_questions()

        updated = manager.start_game(
            room.code,
            request.sid,
            questions,
        )

        broadcast_round(updated)

    except ValueError as exc:

        messages = {

            "HOST_ONLY":
                "방장만 게임을 시작할 수 있습니다.",

            "NOT_ENOUGH_PLAYERS":
                "2명 이상 참가해야 게임을 시작할 수 있습니다.",

            "NO_QUESTIONS":
                "문제 데이터가 없습니다.",

            "INVALID_QUESTIONS_JSON":
                "문제 JSON 파일 형식이 잘못되었습니다.",

            "INVALID_QUESTIONS_FORMAT":
                "문제 데이터 형식이 잘못되었습니다. questions.json의 questions 항목이 배열인지 확인하세요.",

            "INVALID_STATE":
                "현재는 게임을 시작할 수 없습니다.",
        }

        error(
            str(exc),
            messages.get(
                str(exc),
                "게임을 시작할 수 없습니다.",
            ),
        )


# =========================================================
# 버저
# =========================================================

@socketio.on("buzzer_press")
def buzz(data):

    room = manager.room_for_sid(
        request.sid
    )

    if not room:
        return

    round_id = str(
        data.get(
            "round_id",
            "",
        )
    )

    updated, accepted = (
        manager.press_buzzer(
            room.code,
            request.sid,
            round_id,
        )
    )

    if not accepted:

        # 문제 30초가 지난 경우
        if (
            updated.status
            == GameStatus.RESULT
        ):

            socketio.emit(
                "question_timeout",
                {
                    **room_payload(updated),

                    "round_id":
                        round_id,

                    "message":
                        "시간이 초과되었습니다.",

                    "main_answer":
                        updated.current_question.get(
                            "main_answer",
                            updated.current_question.get(
                                "answer",
                                "",
                            ),
                        ),

                    "explanation":
                        updated.current_question.get(
                            "explanation",
                            updated.current_question.get(
                                "description",
                                "",
                            ),
                        ),
                },
                to=updated.code,
            )

            socketio.start_background_task(
                delayed_next,
                updated.code,
            )

        return

    player = updated.players[
        request.sid
    ]

    # =====================================================
    # 버저 성공
    # =====================================================

    socketio.emit(
        "buzzer_locked",
        {
            **room_payload(updated),

            "winner_id":
                request.sid,

            "nickname":
                player.nickname,

            "answer_time_limit":
                ANSWER_TIME_LIMIT,

            "buzzer_received_at":
                updated.buzzer_received_at,
        },
        to=updated.code,
    )

    # =====================================================
    # 버저를 누른 순간부터 10초 타이머 시작
    # =====================================================

    socketio.start_background_task(
        delayed_answer_timeout,
        updated.code,
        request.sid,
        updated.round_id,
    )


# =========================================================
# 답변 제출
# =========================================================

@socketio.on("submit_answer")
def submit(data):

    room = manager.room_for_sid(
        request.sid
    )

    if not room:
        return

    if not room.current_question:
        return

    raw = str(
        data.get(
            "raw_answer",
            "",
        )
    ).strip()[:200]

    round_id = str(
        data.get(
            "round_id",
            "",
        )
    )

    # =====================================================
    # 빈 답안
    # =====================================================

    if not raw:

        return error(
            "EMPTY_ANSWER",
            "답안을 입력하세요.",
        )

    # =====================================================
    # 답안 판정
    # =====================================================

    try:

        result = judge_answer(
            raw,
            room.current_question[
                "accepted_answers"
            ],
        )

    except ValueError as exc:

        return error(
            "ANSWER_JUDGE_ERROR",
            str(exc),
        )

    # =====================================================
    # 유사도 70 이상이면 정답 처리
    # =====================================================

    correct = result.score >= 70

    # =====================================================
    # GameManager 처리
    # =====================================================

    try:

        updated = manager.complete_answer(
            room.code,
            request.sid,
            round_id,
            correct,
        )

    except ValueError as exc:

        return error(
            str(exc),
            "현재 답변 권한이 없습니다.",
        )

    player = updated.players[
        request.sid
    ]

    # =====================================================
    # 상태 계산
    # =====================================================

    round_finished = (
        updated.status
        == GameStatus.RESULT
    )

    can_continue_buzzing = (
        not correct
        and updated.status
        == GameStatus.BUZZ_OPEN
    )

    review_or_better = (
        result.score >= 70
    )

    # =====================================================
    # 결과 방송
    # =====================================================

    socketio.emit(
        "answer_result",
        {
            **room_payload(updated),

            "nickname":
                player.nickname,

            "verdict":
                result.verdict.value,

            "reason":
                result.reason,

            "similarity_score":
                result.score,

            "normalized_input":
                result.normalized_input,

            # questions.json의 answer 사용
            "main_answer":
                updated.current_question.get(
                    "main_answer",
                    updated.current_question.get(
                        "answer",
                        "",
                    ),
                ),

            # questions.json의 description 사용
            "explanation":
                updated.current_question.get(
                    "explanation",
                    updated.current_question.get(
                        "description",
                        "",
                    ),
                ),

            "correct":
                correct,

            "review_or_better":
                review_or_better,

            "round_finished":
                round_finished,

            "can_continue_buzzing":
                can_continue_buzzing,

            "all_failed":
                (
                    not correct
                    and round_finished
                ),
        },
        to=updated.code,
    )

    # =====================================================
    # 라운드 종료
    # =====================================================

    if round_finished:

        socketio.start_background_task(
            delayed_next,
            updated.code,
        )

    else:

        # 오답 후 다른 사람이 버저 가능
        broadcast_state(updated)


# =========================================================
# WebRTC Offer
# =========================================================

@socketio.on("webrtc_offer")
def offer(data):

    emit(
        "webrtc_offer",
        {
            "from_id":
                request.sid,

            "sdp":
                data.get("sdp"),
        },
        to=data.get("target_id"),
    )


# =========================================================
# WebRTC Answer
# =========================================================

@socketio.on("webrtc_answer")
def answer(data):

    emit(
        "webrtc_answer",
        {
            "from_id":
                request.sid,

            "sdp":
                data.get("sdp"),
        },
        to=data.get("target_id"),
    )


# =========================================================
# ICE Candidate
# =========================================================

@socketio.on("ice_candidate")
def ice(data):

    emit(
        "ice_candidate",
        {
            "from_id":
                request.sid,

            "candidate":
                data.get("candidate"),
        },
        to=data.get("target_id"),
    )


# =========================================================
# 연결 종료
# =========================================================

@socketio.on("disconnect")
def disconnect():

    code, room, solo_winner_sid = (
        manager.remove_player(
            request.sid
        )
    )

    if code:

        socketio.emit(
            "peer_left",
            {
                "peer_id":
                    request.sid
            },
            to=code,
        )

    if not room:
        return

    # =====================================================
    # 한 명만 남아서 자동 승리
    # =====================================================

    if solo_winner_sid:

        winner = room.players[
            solo_winner_sid
        ]

        socketio.emit(
            "solo_victory",
            {
                **room_payload(room),

                "winner_id":
                    winner.sid,

                "nickname":
                    winner.nickname,
            },
            to=room.code,
        )

        socketio.start_background_task(
            delayed_lobby_reset,
            room.code,
        )

        return

    # =====================================================
    # 일반적인 참가자 퇴장
    # =====================================================

    broadcast_state(room)


# =========================================================
# 서버 실행
# =========================================================

if __name__ == "__main__":

    import os

    port = int(
        os.environ.get(
            "PORT",
            "5000",
        )
    )

    socketio.run(
        app,
        host="0.0.0.0",
        port=port,
        debug=False,
        allow_unsafe_werkzeug=True,
    )