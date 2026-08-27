import random
import threading
import time
import uuid

from dataclasses import dataclass, field
from enum import Enum


# =========================================================
# 시간 제한
# =========================================================

QUESTION_TIME_LIMIT = 30
ANSWER_TIME_LIMIT = 10


# =========================================================
# 게임 상태
# =========================================================

class GameStatus(str, Enum):
    LOBBY = "LOBBY"
    BUZZ_OPEN = "BUZZ_OPEN"
    ANSWERING = "ANSWERING"
    RESULT = "RESULT"
    GAME_END = "GAME_END"


# =========================================================
# 플레이어
# =========================================================

@dataclass
class Player:
    sid: str
    nickname: str
    score: int = 0
    is_host: bool = False


# =========================================================
# 게임 방
# =========================================================

@dataclass
class GameRoom:
    code: str

    # Config의 기본값
    # 실제 게임에서는 JSON 문제 수를 사용
    total_rounds: int

    players: dict[str, Player] = field(
        default_factory=dict
    )

    status: GameStatus = GameStatus.LOBBY

    # 실제 게임에 사용될 문제 목록
    questions: list[dict] = field(
        default_factory=list
    )

    # 현재 문제 index
    round_index: int = -1

    # 현재 라운드 고유 ID
    round_id: str | None = None

    # 현재 문제 시작 시각
    question_started_at: float | None = None

    # 현재 버저를 잡은 플레이어
    buzzer_winner_sid: str | None = None

    # 버저를 누른 시각
    buzzer_received_at: float | None = None

    # 현재 라운드에서 오답한 플레이어
    buzzer_failed_sids: set[str] = field(
        default_factory=set
    )

    # =====================================================
    # 현재 문제
    # =====================================================

    @property
    def current_question(self):

        if (
            0 <= self.round_index
            < len(self.questions)
        ):
            return self.questions[
                self.round_index
            ]

        return None

    # =====================================================
    # 현재 라운드 번호
    # =====================================================

    @property
    def round_number(self):

        if self.round_index < 0:
            return 0

        return self.round_index + 1

    # =====================================================
    # 공개 플레이어 정보
    # =====================================================

    def public_players(self):

        values = sorted(
            self.players.values(),
            key=lambda p: (
                -p.score,
                p.nickname,
            ),
        )

        return [
            {
                "sid": p.sid,
                "nickname": p.nickname,
                "score": p.score,
                "is_host": p.is_host,
            }
            for p in values
        ]


# =========================================================
# 게임 관리자
# =========================================================

class GameManager:

    def __init__(
        self,
        max_players=4,
        total_rounds=10,
    ):

        self.max_players = max_players

        # 기본값일 뿐.
        # 실제 게임에서는 JSON 문제 수를 사용.
        self.total_rounds = total_rounds

        self.rooms = {}

        self.sid_to_room = {}

        # 여러 Socket.IO 요청이 동시에 들어오는 것을 방지
        self.lock = threading.RLock()

    # =====================================================
    # 방 생성
    # =====================================================

    def create_room(
        self,
        code,
        sid,
        nickname,
    ):

        with self.lock:

            if code in self.rooms:
                raise ValueError(
                    "ROOM_ALREADY_EXISTS"
                )

            room = GameRoom(
                code=code,
                total_rounds=self.total_rounds,
            )

            room.players[sid] = Player(
                sid=sid,
                nickname=nickname,
                is_host=True,
            )

            self.rooms[code] = room

            self.sid_to_room[sid] = code

            return room

    # =====================================================
    # 방 참가
    # =====================================================

    def join_room(
        self,
        code,
        sid,
        nickname,
    ):

        with self.lock:

            room = self.require_room(code)

            if room.status != GameStatus.LOBBY:
                raise ValueError(
                    "GAME_ALREADY_STARTED"
                )

            if len(room.players) >= self.max_players:
                raise ValueError(
                    "ROOM_FULL"
                )

            if any(
                p.nickname == nickname
                for p in room.players.values()
            ):
                raise ValueError(
                    "NICKNAME_ALREADY_USED"
                )

            room.players[sid] = Player(
                sid=sid,
                nickname=nickname,
            )

            self.sid_to_room[sid] = code

            return room

    # =====================================================
    # 게임 시작
    # =====================================================

    def start_game(
        self,
        code,
        sid,
        question_bank,
    ):

        with self.lock:

            room = self.require_room(code)

            player = room.players.get(sid)

            if not player or not player.is_host:
                raise ValueError(
                    "HOST_ONLY"
                )

            if room.status != GameStatus.LOBBY:
                raise ValueError(
                    "INVALID_STATE"
                )

            if len(room.players) < 2:
                raise ValueError(
                    "NOT_ENOUGH_PLAYERS"
                )

            if not question_bank:
                raise ValueError(
                    "NO_QUESTIONS"
                )

            questions = list(question_bank)

            if not questions:
                raise ValueError(
                    "NO_QUESTIONS"
                )

            # 문제 랜덤 섞기
            random.shuffle(questions)

            room.questions = questions

            # 실제 문제 수를 라운드 수로 사용
            room.total_rounds = len(
                room.questions
            )

            # 점수 초기화
            for p in room.players.values():
                p.score = 0

            # 라운드 초기화
            room.round_index = -1
            room.round_id = None
            room.question_started_at = None
            room.buzzer_winner_sid = None
            room.buzzer_received_at = None
            room.buzzer_failed_sids.clear()

            return self._advance_round(room)

    # =====================================================
    # 다음 라운드
    # =====================================================

    def _advance_round(self, room):

        room.round_index += 1

        # 이전 라운드 상태 초기화
        room.buzzer_winner_sid = None
        room.buzzer_received_at = None
        room.buzzer_failed_sids.clear()

        # 모든 문제 종료
        if room.round_index >= len(
            room.questions
        ):

            room.status = GameStatus.GAME_END

            room.round_id = None
            room.question_started_at = None
            room.buzzer_winner_sid = None
            room.buzzer_received_at = None

            return room

        # 새 라운드 ID
        room.round_id = str(
            uuid.uuid4()
        )

        # 문제 시작 시각
        room.question_started_at = time.monotonic()

        # 버저 오픈
        room.status = GameStatus.BUZZ_OPEN

        return room

    # =====================================================
    # 결과 후 다음 라운드
    # =====================================================

    def advance_after_result(self, code):

        with self.lock:

            room = self.require_room(code)

            if room.status != GameStatus.RESULT:
                raise ValueError(
                    "INVALID_STATE"
                )

            return self._advance_round(room)

    # =====================================================
    # 버저 누르기
    # =====================================================

    def press_buzzer(
        self,
        code,
        sid,
        round_id,
    ):

        with self.lock:

            room = self.require_room(code)

            # 버저가 열려 있어야 함
            if room.status != GameStatus.BUZZ_OPEN:
                return room, False

            # 참가자 확인
            if sid not in room.players:
                return room, False

            # 라운드 ID 확인
            if room.round_id != round_id:
                return room, False

            # 이미 오답한 사람은 다시 못 누름
            if sid in room.buzzer_failed_sids:
                return room, False

            # 이미 다른 사람이 버저를 잡았다면 거부
            if room.buzzer_winner_sid is not None:
                return room, False

            # =================================================
            # 문제 30초 제한 확인
            # =================================================

            if room.question_started_at is None:
                return room, False

            elapsed = (
                time.monotonic()
                - room.question_started_at
            )

            if elapsed >= QUESTION_TIME_LIMIT:

                room.status = GameStatus.RESULT

                return room, False

            # =================================================
            # 버저 획득
            # =================================================

            room.buzzer_winner_sid = sid

            room.buzzer_received_at = (
                time.monotonic()
            )

            # 답변 상태
            room.status = GameStatus.ANSWERING

            return room, True

    # =====================================================
    # 답변 완료
    # =====================================================

    def complete_answer(
        self,
        code,
        sid,
        round_id,
        correct,
    ):

        with self.lock:

            room = self.require_room(code)

            # 현재 답변 상태인지 확인
            if room.status != GameStatus.ANSWERING:
                raise ValueError(
                    "INVALID_STATE"
                )

            # 라운드 확인
            if room.round_id != round_id:
                raise ValueError(
                    "ROUND_MISMATCH"
                )

            # 현재 버저를 잡은 사람인지 확인
            if room.buzzer_winner_sid != sid:
                raise ValueError(
                    "NOT_ANSWER_OWNER"
                )

            # 플레이어 존재 확인
            if sid not in room.players:
                raise ValueError(
                    "PLAYER_NOT_FOUND"
                )

            # =================================================
            # 답변 시간 확인
            # =================================================

            if room.buzzer_received_at is None:
                raise ValueError(
                    "ANSWER_TIMEOUT"
                )

            answer_elapsed = (
                time.monotonic()
                - room.buzzer_received_at
            )

            if answer_elapsed > ANSWER_TIME_LIMIT:
                correct = False

            # =================================================
            # 정답
            # =================================================

            if correct:

                room.players[sid].score += 10

                room.status = GameStatus.RESULT

                room.buzzer_winner_sid = None
                room.buzzer_received_at = None

                return room

            # =================================================
            # 오답
            # =================================================

            room.buzzer_failed_sids.add(sid)

            room.buzzer_winner_sid = None
            room.buzzer_received_at = None

            active_players = set(
                room.players.keys()
            )

            failed_players = (
                room.buzzer_failed_sids
            )

            all_failed = (
                active_players.issubset(
                    failed_players
                )
            )

            if all_failed:

                room.status = GameStatus.RESULT

            else:

                room.status = GameStatus.BUZZ_OPEN

            return room

    # =====================================================
    # 문제 30초 시간 초과
    # =====================================================

    def timeout_question(
        self,
        code,
        round_id,
    ):

        with self.lock:

            room = self.require_room(code)

            # 이미 다른 상태로 변경됐다면 무시
            if room.status != GameStatus.BUZZ_OPEN:
                return room, False

            # 오래된 라운드의 타이머라면 무시
            if room.round_id != round_id:
                return room, False

            if room.question_started_at is None:
                return room, False

            elapsed = (
                time.monotonic()
                - room.question_started_at
            )

            # 실제로 30초가 아직 지나지 않았다면 무시
            if elapsed < QUESTION_TIME_LIMIT:
                return room, False

            room.status = GameStatus.RESULT

            room.buzzer_winner_sid = None
            room.buzzer_received_at = None

            return room, True

    # =====================================================
    # 답변 10초 시간 초과
    # =====================================================

    def timeout_answer(
        self,
        code,
        sid,
        round_id,
    ):

        with self.lock:

            room = self.require_room(code)

            # 현재 답변 상태가 아니면 무시
            if room.status != GameStatus.ANSWERING:
                return room, False

            # 오래된 라운드라면 무시
            if room.round_id != round_id:
                return room, False

            # 현재 답변자가 아니면 무시
            if room.buzzer_winner_sid != sid:
                return room, False

            if room.buzzer_received_at is None:
                return room, False

            elapsed = (
                time.monotonic()
                - room.buzzer_received_at
            )

            # 실제로 10초가 아직 지나지 않았다면 무시
            if elapsed < ANSWER_TIME_LIMIT:
                return room, False

            # =================================================
            # 시간 초과 = 오답
            # =================================================

            room.buzzer_failed_sids.add(sid)

            room.buzzer_winner_sid = None
            room.buzzer_received_at = None

            active_players = set(
                room.players.keys()
            )

            failed_players = (
                room.buzzer_failed_sids
            )

            all_failed = (
                active_players.issubset(
                    failed_players
                )
            )

            if all_failed:

                room.status = GameStatus.RESULT

            else:

                room.status = GameStatus.BUZZ_OPEN

            return room, True

    # =====================================================
    # 대기실로 초기화
    # =====================================================

    def reset_to_lobby(self, code):

        with self.lock:

            room = self.require_room(code)

            room.status = GameStatus.LOBBY

            room.questions = []

            room.round_index = -1

            room.round_id = None

            room.question_started_at = None

            room.buzzer_winner_sid = None

            room.buzzer_received_at = None

            room.buzzer_failed_sids.clear()

            for p in room.players.values():
                p.score = 0

            room.total_rounds = (
                self.total_rounds
            )

            return room

    # =====================================================
    # SID로 방 찾기
    # =====================================================

    def room_for_sid(self, sid):

        with self.lock:

            code = self.sid_to_room.get(sid)

            if not code:
                return None

            return self.rooms.get(code)

    # =====================================================
    # 플레이어 퇴장
    # =====================================================

    def remove_player(self, sid):

        with self.lock:

            code = self.sid_to_room.pop(
                sid,
                None,
            )

            if not code:
                return None, None, None

            room = self.rooms.get(code)

            if not room:
                return code, None, None

            was_running = room.status in {
                GameStatus.BUZZ_OPEN,
                GameStatus.ANSWERING,
                GameStatus.RESULT,
            }

            removed = room.players.pop(
                sid,
                None,
            )

            room.buzzer_failed_sids.discard(
                sid
            )

            if not room.players:

                self.rooms.pop(
                    code,
                    None,
                )

                return code, None, None

            # 방장이 나갔다면 다음 사람에게 방장
            if removed and removed.is_host:

                next_player = next(
                    iter(
                        room.players.values()
                    )
                )

                next_player.is_host = True

            # 게임 중 한 명만 남으면 자동 승리
            if (
                was_running
                and len(room.players) == 1
            ):

                winner = next(
                    iter(
                        room.players.values()
                    )
                )

                room.status = GameStatus.GAME_END

                room.round_id = None
                room.question_started_at = None
                room.buzzer_winner_sid = None
                room.buzzer_received_at = None

                return (
                    code,
                    room,
                    winner.sid,
                )

            # 현재 답변 중인 사람이 나간 경우
            if (
                room.buzzer_winner_sid == sid
                and room.status
                == GameStatus.ANSWERING
            ):

                room.buzzer_winner_sid = None
                room.buzzer_received_at = None

                active_players = set(
                    room.players.keys()
                )

                all_failed = (
                    active_players.issubset(
                        room.buzzer_failed_sids
                    )
                )

                if all_failed:

                    room.status = (
                        GameStatus.RESULT
                    )

                else:

                    room.status = (
                        GameStatus.BUZZ_OPEN
                    )

            return code, room, None

    # =====================================================
    # 방 존재 확인
    # =====================================================

    def require_room(self, code):

        room = self.rooms.get(code)

        if room is None:
            raise ValueError(
                "ROOM_NOT_FOUND"
            )

        return room