# -*- coding: utf-8 -*-
"""
protector 정책 단일 진실원본(SSOT, Single Source of Truth)

- 요금 계산(기본료 / 시간 요금 / 거리 요금 / 추가 요금 / 할인 / 최종 금액)
- 취소·환불 경계 기준 (24시간 이상 100% / 2시간 이상~24시간 미만 50% / 2시간 미만 0%)
- 매니저 지각·노쇼·결근·매니저 취소 보상 기준
- 데모(체험용) vs 실제 연동 구분 플래그
- 개인정보 보관 기간(파기 정책) 및 RBAC(역할별 접근 범위) 정의
- SOS 수신자·처리 절차·위치 지연(stale) 기준
- 어르신·보호자 친화 상태 라벨(쉬운 한국어)

모든 API·화면·테스트는 이 파일의 정의를 사용한다.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Dict, Iterable, List, Optional

# ---------------------------------------------------------------- 1. 데모/체험용 구분
DEMO_MODE = True

DEMO_NOTICE = "체험용 데모입니다. 실제 결제·본인인증·문자/알림톡 발송·119 신고는 외부로 전송되지 않습니다."

DEMO_FEATURES = {
    "storage": {"demo": True, "label": "체험용 · 내 컴퓨터(로컬 SQLite DB)에만 저장"},
    "identity_verification": {"demo": True, "label": "체험용 · 모의 본인인증 (실제 SMS 미발송)"},
    "payment": {"demo": True, "label": "체험용 · 모의 결제 (카드사 청구 없음)"},
    "location": {"demo": True, "label": "체험용 · 위치 시뮬레이션 (실제 GPS 아님)"},
    "accounts": {"demo": True, "label": "체험용 계정 · 데모 비밀번호 1234"},
    "sos": {"demo": True, "external_dispatch": False,
            "label": "체험용 · SOS는 수신자 앱 알림만 기록 (119 자동 신고 없음)"},
    "alimtalk": {"demo": True, "simulated": True,
                 "label": "체험용 · 알림톡 발송 내역만 기록 (실제 카카오톡 미발송)"},
    "insurance": {"demo": True, "label": "체험용 · 보험 가입 상태는 관리자 수기 확인값"},
    "credential": {"demo": True, "label": "체험용 · 자격 확인 상태는 관리자 수기 확인값"},
    "share_link": {"demo": True, "label": "체험용 · 공유 링크는 링크를 아는 사람이면 누구나 열람"},
}

# ---------------------------------------------------------------- 2. 요금 계산 SSOT
DEFAULT_PRICING = {
    "base_fare": 30000,      # 기본요금 (min_hours 포함)
    "min_hours": 3,          # 기본 포함 시간
    "hourly_rate": 10000,    # 초과 1시간당
    "per_km": 1000,          # km당 거리 요금
    "min_distance_fee": 10000,  # 거리 요금 최소 금액 (이동 시)
    "extra_fee": 0,          # 추가 요금 (기본 0, 관리자 설정)
    "wheelchair_fee": 0,     # 휠체어 이용 추가 요금 (기본 0)
    "cancel_free_hours": 24, # 100% 환불 경계(이상)
    "cancel_partial_hours": 2,  # 50% 환불 경계(이상)
    "cancel_partial_rate": 50,  # 부분 환불 비율
}

MONEY_UNIT = 10  # 원 단위 반올림(10원)


def _round_money(n: float) -> int:
    return int(round((n or 0) / MONEY_UNIT) * MONEY_UNIT)


def calc_quote(
    distance_km: float = 0,
    hours: float = 3,
    *,
    pricing: Optional[Dict[str, Any]] = None,
    coupon: Optional[Dict[str, Any]] = None,
    wheelchair: str = "없음",
) -> Dict[str, Any]:
    """요금 견적 단일 진실원본.

    반환되는 lines 는 화면·영수증·테스트가 그대로 사용하는 항목별 분해다.
    - 기본료(base_fare): min_hours 시간 포함
    - 시간 요금(time_fee): (hours - min_hours) × hourly_rate (최소 0)
    - 거리 요금(distance_fee): max(min_distance_fee, distance_km × per_km) (이동 거리 > 0 일 때)
    - 추가 요금(extra_fee): 관리자 추가요금 + 휠체어 추가요금
    - 할인(discount): 쿠폰(금액/비율, 최소 결제금액 조건)
    - 최종 금액(total) = max(0, amount - discount)
    """
    p = dict(DEFAULT_PRICING)
    if pricing:
        p.update({k: v for k, v in pricing.items() if v is not None})

    base_fare = int(p["base_fare"])
    min_hours = float(p["min_hours"])
    hourly_rate = int(p["hourly_rate"])
    per_km = int(p["per_km"])
    min_distance_fee = int(p.get("min_distance_fee", 10000))
    extra_fee_setting = int(p.get("extra_fee", 0) or 0)
    wheelchair_fee_setting = int(p.get("wheelchair_fee", 0) or 0)

    dist = float(distance_km or 0)
    hrs = float(hours or min_hours)

    time_fee = _round_money(max(0.0, hrs - min_hours) * hourly_rate)
    extra_hours = max(0.0, hrs - min_hours)

    if dist > 0:
        distance_fee = max(min_distance_fee, _round_money(dist * per_km))
    else:
        distance_fee = 0

    wheelchair_fee = wheelchair_fee_setting if (wheelchair == "있음") else 0
    extra_fee = extra_fee_setting + wheelchair_fee

    amount = base_fare + time_fee + distance_fee + extra_fee
    discount = 0
    applied_coupon = None
    if coupon:
        try:
            min_amount = int(coupon.get("min_amount") or 0)
        except Exception:
            min_amount = 0
        if amount >= min_amount:
            if coupon.get("discount_type") == "percent":
                discount = _round_money(amount * float(coupon.get("discount_value") or 0) / 100)
            else:
                discount = int(coupon.get("discount_value") or 0)
            discount = min(max(0, discount), amount)
            applied_coupon = coupon
    total = max(0, amount - discount)

    lines = [
        {"key": "base_fare", "label": "기본료", "detail": f"{min_hours:g}시간 포함", "amount": base_fare},
        {"key": "time_fee", "label": "시간 요금", "detail": f"{extra_hours:g}시간 × {hourly_rate:,}원", "amount": time_fee},
        {"key": "distance_fee", "label": "거리 요금", "detail": f"{dist:g}km × {per_km:,}원(최소 {min_distance_fee:,}원)", "amount": distance_fee},
        {"key": "extra_fee", "label": "추가 요금",
         "detail": ("휠체어 이용 " if wheelchair_fee else "") + ("관리자 추가요금" if extra_fee_setting else "해당 없음"),
         "amount": extra_fee},
    ]
    if discount:
        lines.append({"key": "discount", "label": "쿠폰 할인", "detail": (applied_coupon or {}).get("title", "쿠폰"), "amount": -discount})

    breakdown = (
        f"기본료 {base_fare:,}원 + 시간 요금 {time_fee:,}원 + 거리 요금 {distance_fee:,}원"
        + (f" + 추가 요금 {extra_fee:,}원" if extra_fee else "")
        + (f" - 쿠폰 할인 {discount:,}원" if discount else "")
    )
    return {
        "amount": amount,
        "base_fare": base_fare,
        "min_hours": min_hours,
        "hours": hrs,
        "extra_hours": extra_hours,
        "hourly_rate": hourly_rate,
        "per_km": per_km,
        "time_fee": time_fee,
        "distance_km": dist,
        "distance_fee": distance_fee,
        "extra_fee": extra_fee,
        "wheelchair_fee": wheelchair_fee,
        "subtotal": amount,
        "discount": discount,
        "total": total,
        "coupon": applied_coupon,
        "lines": lines,
        "breakdown": breakdown,
        "is_demo": DEMO_MODE,
        "demo_notice": "체험용 모의 결제 — 실제 카드사 청구는 없습니다.",
    }


def pricing_from_settings(get_setting) -> Dict[str, Any]:
    """app.py 의 setting() 함수를 주입해 pricing dict 생성."""
    p = dict(DEFAULT_PRICING)
    for k, default in DEFAULT_PRICING.items():
        raw = get_setting(k, default)
        try:
            p[k] = float(raw) if k in ("min_hours",) else int(float(raw))
        except (TypeError, ValueError):
            p[k] = default
    # 희망 휠체어 추가요금은 선택 설정키
    try:
        p["wheelchair_fee"] = int(float(get_setting("wheelchair_fee", p.get("wheelchair_fee", 0)) or 0))
    except (TypeError, ValueError):
        pass
    return p


# ---------------------------------------------------------------- 3. 취소·환불 경계 SSOT
# 경계 기준(명시):
#   이용 시작 시각까지 남은 시간(hours_left) 기준
#   - hours_left >= 24        : 100% 환불  (24시간 전 '이상')
#   - 2 <= hours_left < 24    :  50% 환불  (24시간 전 '미만' ~ 2시간 전 '이상')
#   - hours_left < 2          :   0% 환불  (2시간 전 '미만')
CANCEL_POLICY = [
    {
        "key": "full", "label": "이용 24시간 전 이상 취소", "refund_rate": 100,
        "min_hours": 24, "max_hours": None, "boundary": "남은 시간 ≥ 24시간 (24시간 전 시각 포함)",
        "rule": "이용 시작 24시간 전 '이상' 시점이면 결제금액 100% 환불",
    },
    {
        "key": "partial", "label": "24시간 미만 ~ 2시간 전 이상 취소", "refund_rate": 50,
        "min_hours": 2, "max_hours": 24, "boundary": "2시간 ≤ 남은 시간 < 24시간 (2시간 전 시각 포함, 24시간 전 시각 미포함)",
        "rule": "이용 시작 24시간 전 '미만' ~ 2시간 전 '이상' 시점이면 결제금액 50% 환불",
    },
    {
        "key": "none", "label": "이용 2시간 전 미만 취소", "refund_rate": 0,
        "min_hours": None, "max_hours": 2, "boundary": "남은 시간 < 2시간 (2시간 전 시각 미포함)",
        "rule": "이용 시작 2시간 전 '미만' 시점이면 환불 불가(0%)",
    },
]

CANCEL_POLICY_TEXT = [
    "예약 24시간 전 이상 취소: 결제금액 100% 환불 (24시간 전 시각 포함)",
    "예약 24시간 전 미만 ~ 2시간 전 이상 취소: 결제금액 50% 환불 (2시간 전 시각 포함, 24시간 전 시각 미포함)",
    "예약 2시간 전 미만 취소: 환불 불가 0% (2시간 전 시각 미포함)",
]


def cancel_refund_rate(hours_left: float, pricing: Optional[Dict[str, Any]] = None) -> int:
    """남은 시간(시간 단위)으로 환불 비율(100/50/0)을 결정한다."""
    p = dict(DEFAULT_PRICING)
    if pricing:
        p.update(pricing)
    free_h = float(p.get("cancel_free_hours", 24))
    partial_h = float(p.get("cancel_partial_hours", 2))
    partial_rate = int(p.get("cancel_partial_rate", 50))
    if hours_left >= free_h:
        return 100
    if hours_left >= partial_h:
        return partial_rate
    return 0


def cancel_quote(
    total: int,
    hours_left: float,
    pricing: Optional[Dict[str, Any]] = None,
    *,
    now: Optional[dt.datetime] = None,
    start_at: Optional[dt.datetime] = None,
) -> Dict[str, Any]:
    """취소 시점 기준 환불 견적(미리보기·실행 공용 SSOT)."""
    if hours_left is None and start_at is not None:
        hours_left = (start_at - (now or dt.datetime.now())).total_seconds() / 3600.0
    hours_left = float(hours_left or 0)
    rate = cancel_refund_rate(hours_left, pricing)
    total = int(total or 0)
    refund = int(round(total * rate / 100.0))
    tier = {100: "full", 50: "partial", 0: "none"}[rate] if rate in (100, 50, 0) else (
        "full" if rate >= 100 else ("none" if rate <= 0 else "partial"))
    label = {"full": "24시간 전 이상 취소 (100% 환불)",
             "partial": "24시간 미만 ~ 2시간 전 이상 취소 (50% 환불)",
             "none": "2시간 전 미만 취소 (환불 불가)"}[tier]
    return {
        "tier": tier,
        "tier_label": label,
        "refund_rate": rate,
        "refund_amount": refund,
        "refund": refund,           # 기존 응답 호환 키
        "free_cancel": rate == 100,  # 기존 응답 호환 키
        "hours_left": round(hours_left, 2),
        "total": total,
        "policy_text": CANCEL_POLICY_TEXT,
        "boundary_note": "경계 시각은 '이상/미만'으로 명시: 24시간 전 정각=100%, 2시간 전 정각=50%, 그 미만=0%",
        "is_demo": DEMO_MODE,
    }


def booking_start_at(booking_date: str, depart_time: str) -> Optional[dt.datetime]:
    try:
        return dt.datetime.fromisoformat(f"{str(booking_date)[:10]} {str(depart_time)[:5]}")
    except Exception:
        return None


# ---------------------------------------------------------------- 4. 지각·노쇼·매니저 취소 보상 SSOT
LATE_POLICY = [
    {"key": "on_time", "label": "정시 또는 10분 미만 지각", "min_late": None, "max_late": 10,
     "deduction_rate": 0, "refund_rate": 0,
     "rule": "10분 미만 지각은 감액·환불 없음"},
    {"key": "late_minor", "label": "10분 이상 ~ 30분 미만 지각", "min_late": 10, "max_late": 30,
     "deduction_rate": 10, "refund_rate": 10,
     "rule": "10분 이상 30분 미만 지각 → 매니저 정산 자동 10% 감액, 보호자 결제금액 10% 환불"},
    {"key": "late_major", "label": "30분 이상 지각", "min_late": 30, "max_late": None,
     "deduction_rate": 30, "refund_rate": 30,
     "rule": "30분 이상 지각 → 매니저 정산 자동 30% 감액, 보호자 결제금액 30% 환불"},
]

NOSHOW_POLICY = {
    "key": "no_show", "label": "노쇼 · 결근 (무단 미출근)",
    "deduction_rate": 100, "refund_rate": 100, "replacement": True,
    "rule": "노쇼·결근 시 보호자 결제금액 100% 환불, 매니저 정산 100% 몰수(0원 지급), 대체 매칭 우선 진행(관리자 알림·긴급 구인 노출)",
}

MANAGER_CANCEL_POLICY = {
    "key": "manager_cancel", "label": "매니저 사정으로 예약 취소",
    "deduction_rate": 0, "refund_rate": 100, "replacement": True,
    "rule": "매니저가 예약을 취소하면 취소 시점과 무관하게 보호자 결제금액 100% 환불, 매니저 패널티 1회 부과, 대체 매칭 우선 진행",
}

COMPENSATION_POLICY_TEXT = [
    "매니저 지각 10분 이상 30분 미만: 매니저 정산 10% 자동 감액 · 보호자 결제금액 10% 환불",
    "매니저 지각 30분 이상: 매니저 정산 30% 자동 감액 · 보호자 결제금액 30% 환불",
    "매니저 노쇼·결근(무단 미출근): 보호자 결제금액 100% 환불 · 매니저 정산 100% 몰수 · 대체 매칭 우선 진행",
    "매니저 사정으로 예약 취소: 시점과 무관하게 보호자 100% 환불 · 매니저 패널티 1회 · 대체 매칭 우선 진행",
    "경계: 지각 10분 정각·30분 정각은 '이상' 구간에 포함",
]


def comp_policy_entry(kind: str) -> Dict[str, Any]:
    if kind == "late":
        return {"key": "late", "label": "매니저 지각", "tiers": LATE_POLICY}
    if kind == "no_show":
        return {"key": "no_show", "label": "매니저 노쇼·결근", "tiers": [NOSHOW_POLICY]}
    return {"key": "manager_cancel", "label": "매니저 취소", "tiers": [MANAGER_CANCEL_POLICY]}


def calc_compensation(kind: str, total: int, late_minutes: int = 0) -> Dict[str, Any]:
    """지각/노쇼/매니저취소 보상 계산 SSOT. (기준 금액: 보호자 결제금액 total)"""
    total = int(total or 0)
    late_minutes = int(late_minutes or 0)
    if kind == "late":
        if late_minutes >= 30:
            entry = LATE_POLICY[2]
        elif late_minutes >= 10:
            entry = LATE_POLICY[1]
        else:
            entry = LATE_POLICY[0]
        label = entry["label"]
        key = entry["key"]
    elif kind == "no_show":
        entry = NOSHOW_POLICY
        label, key = entry["label"], entry["key"]
    elif kind == "manager_cancel":
        entry = MANAGER_CANCEL_POLICY
        label, key = entry["label"], entry["key"]
    else:
        raise ValueError(f"unknown compensation kind: {kind}")
    deduction_rate = int(entry["deduction_rate"])
    refund_rate = int(entry["refund_rate"])
    refund_amount = int(round(total * refund_rate / 100.0))
    manager_deduction = int(round(total * deduction_rate / 100.0))
    return {
        "kind": kind, "key": key, "label": label,
        "late_minutes": late_minutes if kind == "late" else 0,
        "deduction_rate": deduction_rate, "refund_rate": refund_rate,
        "refund_amount": refund_amount,
        "manager_deduction": manager_deduction,
        "replacement_required": bool(entry.get("replacement", False)) or kind == "no_show",
        "rule": entry["rule"],
        "is_demo": DEMO_MODE,
        "note": "체험용 계산입니다. 실제 정산·환불은 PG/세무 연동 후 이루어집니다.",
    }


# ---------------------------------------------------------------- 5. 어르신·보호자 친화 상태 라벨
STATUS_LABELS = {
    "received": "도우미 찾는 중",
    "matched": "도우미 확정",
    "in_progress": "동행 중",
    "completed": "이용 완료",
    "cancelled": "취소됨",
}
GIG_STATUS_LABELS = {
    "received": "도우미 찾는 중",
    "matched": "도우미 확정",
    "in_progress": "간병 중",
    "completed": "이용 완료",
    "cancelled": "취소됨",
}

# ---------------------------------------------------------------- 6. 간병 구인 전용 양식 정의
CARE_SHIFTS = [
    {"key": "day", "label": "주간", "default_time": ("07:00", "19:00")},
    {"key": "night", "label": "야간", "default_time": ("19:00", "07:00")},
    {"key": "live_in", "label": "상주(입원실 상주)", "default_time": ("00:00", "24:00")},
    {"key": "shift", "label": "교대(주·야 교대)", "default_time": ("07:00", "19:00")},
]
CARE_SCOPES = [
    {"key": "meal", "label": "식사 보조"},
    {"key": "move", "label": "이동 보조 (휠체어·부축)"},
    {"key": "hygiene", "label": "위생 관리 (세면·배설)"},
    {"key": "medication", "label": "복약 체크"},
    {"key": "position", "label": "체위 변경"},
    {"key": "vital", "label": "활력징후 확인"},
    {"key": "talk", "label": "말벗·정서 지원"},
]

WALK_FORM_FIELDS = [
    {"key": "booking_date", "label": "동행 날짜", "type": "date", "required": True},
    {"key": "depart_time", "label": "출발 시간", "type": "time", "required": True},
    {"key": "treat_time", "label": "진료 시간", "type": "time", "required": True},
    {"key": "care_hours", "label": "이용 시간(시간)", "type": "number", "required": True},
    {"key": "from_addr", "label": "출발지", "type": "address", "required": True},
    {"key": "to_addr", "label": "도착지(병원)", "type": "address", "required": True},
    {"key": "home_addr", "label": "귀가지", "type": "address", "required": True},
    {"key": "wheelchair", "label": "휠체어", "type": "choice", "options": ["없음", "있음"]},
    {"key": "request_note", "label": "요청사항", "type": "textarea"},
]
CARE_FORM_FIELDS = [
    {"key": "start_date", "label": "간병 시작일", "type": "date", "required": True},
    {"key": "end_date", "label": "간병 종료일", "type": "date", "required": True},
    {"key": "shift", "label": "교대 시간", "type": "choice", "options": ["주간", "야간", "상주", "교대"], "required": True},
    {"key": "start_time", "label": "시작 시각", "type": "time", "required": True},
    {"key": "end_time", "label": "종료 시각", "type": "time", "required": True},
    {"key": "place", "label": "간병 장소", "type": "choice", "options": ["병원", "자택"]},
    {"key": "hospital", "label": "병원명", "type": "text"},
    {"key": "ward", "label": "병동", "type": "text", "required": True},
    {"key": "room", "label": "병실", "type": "text", "required": True},
    {"key": "address", "label": "주소", "type": "text"},
    {"key": "care_scope", "label": "필요한 돌봄 범위", "type": "checkbox", "options": [c["label"] for c in CARE_SCOPES]},
    {"key": "precautions", "label": "기타 주의사항", "type": "textarea"},
    {"key": "patient_name", "label": "환자 성함", "type": "text", "required": True},
]

# ---------------------------------------------------------------- 7. SOS / 위치 기준
SOS_CANCEL_GRACE_SECONDS = 10
SOS_STALE_AFTER_SECONDS = 120   # 2분 경과 → 연결 지연
SOS_OLD_AFTER_SECONDS = 300     # 5분 경과 → 오래된 위치

SOS_STATUS_LABELS = {
    "sending": "전송 중",
    "acknowledged": "수신 확인",
    "failed": "전송 실패",
    "cancelled": "오발송 취소",
}

SOS_RECIPIENTS = [
    {"key": "admin", "label": "관리자 관제", "desc": "24시간 관제 화면 · 관리자 전원에게 앱 알림/경보"},
    {"key": "manager", "label": "담당 매니저", "desc": "예약에 배정된 매니저에게 앱 알림 + 문자(체험용)"},
    {"key": "guardian", "label": "담당 보호자", "desc": "매니저가 발동한 경우 예약의 보호자에게 앱 알림"},
    {"key": "emergency", "label": "지정 비상연락망", "desc": "보호자 정보에 등록된 비상연락처 (문자 체험용 발송)"},
]

SOS_PROCEDURE = [
    "1. 보호자 또는 매니저가 예약 화면에서 SOS 버튼을 누릅니다.",
    "2. SOS 발동 후 10초 유예 시간 동안 '오발송 취소'를 누르면 발송이 취소됩니다.",
    "3. 10초가 지나면 관리자 관제·담당 매니저(또는 담당 보호자)·지정 비상연락망에 동시 전송됩니다.",
    "4. 수신자(관리자/담당자)가 '수신 확인'을 누르면 상태가 '수신 확인'으로 바뀝니다.",
    "5. 전송 실패 시 '재시도' 버튼으로 다시 전송하며, 실패 사유와 재시도 횟수를 기록합니다.",
    "6. 체험용 데모에서는 119 등 외부 기관으로 실제 신고가 전송되지 않으며, 수신자 앱 알림과 기록만 저장됩니다.",
]

LOCATION_POLICY = {
    "stale_after_seconds": SOS_STALE_AFTER_SECONDS,
    "old_after_seconds": SOS_OLD_AFTER_SECONDS,
    "labels": {"ok": "정상", "delay": "연결 지연 (2분 이상)", "old": "오래된 위치 (5분 이상)", "unknown": "위치 미수신"},
    "note": "마지막 위치 수신 시각을 표시하고, 2분 이상 경과 시 '연결 지연', 5분 이상 경과 시 '오래된 위치' 경고를 표시합니다. (체험용 위치 시뮬레이션)",
}


def location_staleness(age_seconds: Optional[float]) -> Dict[str, Any]:
    """마지막 위치 수신 후 경과 시간(초)으로 지연 등급을 계산한다."""
    if age_seconds is None:
        return {"level": "unknown", "label": LOCATION_POLICY["labels"]["unknown"], "stale": True,
                "warning": "위치 정보가 아직 수신되지 않았습니다.", "age_seconds": None}
    age = max(0.0, float(age_seconds))
    if age >= SOS_OLD_AFTER_SECONDS:
        return {"level": "old", "label": LOCATION_POLICY["labels"]["old"], "stale": True,
                "warning": "오래된 위치입니다. 마지막 수신 후 5분 이상 지났습니다.", "age_seconds": round(age, 1)}
    if age >= SOS_STALE_AFTER_SECONDS:
        return {"level": "delay", "label": LOCATION_POLICY["labels"]["delay"], "stale": True,
                "warning": "연결 지연: 마지막 위치가 2분 이상 지났습니다.", "age_seconds": round(age, 1)}
    return {"level": "ok", "label": LOCATION_POLICY["labels"]["ok"], "stale": False,
            "warning": None, "age_seconds": round(age, 1)}


# ---------------------------------------------------------------- 8. 개인정보 보관·파기 정책
RETENTION_POLICY = [
    {"key": "location", "label": "위치정보 (마지막 수신 위치)", "retention_days": 30,
     "basis": "서비스 제공 목적 · 위치정보의 보호 및 이용 등에 관한 법률", "auto": True,
     "scope": "bookings.manager_lat / manager_lng / manager_loc_at, sos_events.lat / lng", "trigger": "보관기간 경과 시 자동 파기"},
    {"key": "care_reports", "label": "진료 3줄 요약 리포트", "retention_days": 365,
     "basis": "진료 동행 기록 · 분쟁 대응", "auto": True,
     "scope": "care_reports / report_photos", "trigger": "보관기간 경과 또는 환자 정보 삭제·예약 리포트 삭제 시 즉시 파기"},
    {"key": "report_photos", "label": "처방전·영수증·예약증 사진", "retention_days": 365,
     "basis": "진료 증빙 보관", "auto": True,
     "scope": "report_photos + uploads/reports 파일", "trigger": "보관기간 경과 또는 삭제 요청 시 파일·DB 행 즉시 삭제"},
    {"key": "sos", "label": "SOS 긴급호출 기록", "retention_days": 365,
     "basis": "안전사고 대응 기록", "auto": True,
     "scope": "sos_events / sos_dispatches", "trigger": "보관기간 경과 시 자동 파기"},
    {"key": "alimtalk", "label": "알림톡(체험용) 발송 내역", "retention_days": 180,
     "basis": "발송 이력 관리", "auto": True,
     "scope": "alimtalk_logs", "trigger": "보관기간 경과 시 자동 파기"},
    {"key": "notifications", "label": "앱 알림 내역", "retention_days": 90,
     "basis": "서비스 안내 이력", "auto": True, "scope": "notifications", "trigger": "보관기간 경과 시 자동 파기"},
    {"key": "searches", "label": "검색어 기록", "retention_days": 30,
     "basis": "검색 편의 기능", "auto": True, "scope": "searches", "trigger": "보관기간 경과 시 자동 파기"},
    {"key": "audit_logs", "label": "개인정보 접근 감사로그", "retention_days": 1095,
     "basis": "개인정보보호법 접속기록 보관(3년)", "auto": True,
     "scope": "audit_logs", "trigger": "보관기간(3년) 경과 시 자동 파기"},
]

RETENTION_IMMEDIATE = [
    "환자 정보 삭제 요청 시: 환자 행 즉시 삭제 + 연결된 위치정보 즉시 삭제",
    "진료 리포트 삭제 요청 시: 리포트·사진 DB 행과 업로드 파일 즉시 삭제(잔존 데이터 없음)",
    "회원 탈퇴(서비스 해지) 시: 프로필·연락처 등 개인 식별 정보 즉시 비식별화/삭제",
    "체험용 데모의 모든 데이터는 로컬 SQLite에만 저장되며 외부로 전송되지 않습니다.",
]


def retention_by_key(key: str) -> Optional[Dict[str, Any]]:
    for r in RETENTION_POLICY:
        if r["key"] == key:
            return r
    return None


# ---------------------------------------------------------------- 9. RBAC (역할별 접근 범위)
RBAC_MATRIX = [
    {"resource": "예약 상세 (booking)", "guardian": "본인 예약만", "manager": "지원했거나 배정된 예약만", "admin": "전체"},
    {"resource": "실시간 위치 (live)", "guardian": "본인 예약만", "manager": "본인에게 배정된 예약만", "admin": "전체"},
    {"resource": "환자 정보 (patients)", "guardian": "본인이 등록·연동한 환자만", "manager": "배정/지원한 예약의 환자만", "admin": "전체"},
    {"resource": "진료 리포트·사진", "guardian": "본인 예약의 리포트만", "manager": "본인이 작성한(배정된) 예약만", "admin": "전체"},
    {"resource": "SOS 이벤트", "guardian": "본인이 발동했거나 본인 예약 관련만", "manager": "본인이 발동했거나 배정된 예약 관련만", "admin": "전체"},
    {"resource": "예약 취소·고용", "guardian": "본인 예약만", "manager": "배정된 예약의 상태 변경만", "admin": "전체 + 강제 취소·보상 처리"},
    {"resource": "감사로그·파기·보관정책", "guardian": "접근 불가(403)", "manager": "접근 불가(403)", "admin": "전체"},
    {"resource": "관리자 API (/api/admin/*)", "guardian": "접근 불가(403)", "manager": "접근 불가(403)", "admin": "전체"},
]

RBAC_DENIED_MESSAGE = "권한이 없습니다. 이 정보를 볼 수 있는 사람이 아닙니다."

# ---------------------------------------------------------------- 10. 자격·보험 확인 라벨
CREDENTIAL_STATUS_LABELS = {
    "unverified": "체험용·미확인",
    "pending": "확인 대기",
    "verified": "확인됨",
}
INSURANCE_STATUS_LABELS = {
    "unverified": "체험용·미확인",
    "pending": "확인 대기",
    "verified": "체험용·가입 확인됨",
}

REPORT_PHOTO_KINDS = [
    {"key": "prescription", "label": "처방전"},
    {"key": "receipt", "label": "영수증"},
    {"key": "appointment", "label": "예약증"},
]

MED_SLOTS = [
    {"key": "morning", "label": "아침"},
    {"key": "lunch", "label": "점심"},
    {"key": "evening", "label": "저녁"},
]


def status_label(status: str, kind: str = "walk") -> str:
    return (GIG_STATUS_LABELS if kind == "gig" else STATUS_LABELS).get(status, status)


def demo_payload() -> Dict[str, Any]:
    return {
        "demo_mode": DEMO_MODE,
        "demo_notice": DEMO_NOTICE,
        "features": DEMO_FEATURES,
        "badge_text": "체험용",
    }
