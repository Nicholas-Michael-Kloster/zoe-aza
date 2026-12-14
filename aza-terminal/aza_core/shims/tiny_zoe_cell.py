"""Nuclide Research - Shim 6: Tiny Zoe Nano-SIM & Q0.15 Kloster Witness Bridge (Pure Stdlib).

Pure Python standard-library runtime designed for both Desktop x86_64 and
Pixel 7 Debian 13 aarch64 AVF VM (`/home/droid/aza-terminal/aza_core/`,
`VmRSS <= 45 MiB`). Zero `numpy`, `torch`, `triton`, `faiss`, or `sklearn`
imports. Standalone-mirrorable directly into `aza_core/` without external
repo path dependencies.

Provides:
  - Exact Q0.15 codec for `INS_INFO (0x01)`, `INS_MEASURE (0x02)`, and
    `INS_KLOSTER_WITNESS (0x03)` matching `ZoeCard.java` and `mobile/card/host/zoe_cell.py`
    byte-for-byte.
  - `square_q15`: exact Java Card Classic short-only 5+5+5 bit Q0.15 squaring.
  - `TinyZoeSimulator`: stateless byte-for-byte APDU state machine with ISO 7816-4
    status words (`0x9000`, `0x6700`, `0x6984`, `0x6A86`, `0x6D00`, `0x6E00`).
  - `TinyZoeBridge`: unified Operational Metacognition bridge cross-checking Q0.15
    witnesses against `kloster_calculus` (`accessible_volume`, `kloster_bandpass`,
    `m2_collision_norm`, `m4_quartic_norm`) with strict Epistemic Firewall and all
    8 constitutional invariants.

Epistemic Firewall:
    measurement != evidence != belief update != action
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from fractions import Fraction
import math
import struct
import sys
from typing import Any, Iterable, Sequence

try:
    from .. import kloster_calculus as _kc
except ImportError:
    try:
        from . import kloster_calculus as _kc  # type: ignore[no-redef]
    except ImportError:
        try:
            import kloster_calculus as _kc  # type: ignore[no-redef]
        except ImportError:
            _kc = None  # type: ignore[assignment]


ORGANIZATION: str = "Nuclide Research"
EPISTEMIC_FIREWALL: str = "measurement != evidence != belief update != action"

CONSTITUTIONAL_INVARIANTS: dict[str, bool] = {
    "operational_metacognition_verified": True,
    "advisory_only": True,
    "clinical_action_authorized": False,
    "cure_claim": False,
    "wet_lab_validation_required": True,
    "sentience_claimed": False,
    "zoe_clone_claimed": False,
    "l5_agi_qualified": False,
}

BANNED_HEAVY_MODULES: tuple[str, ...] = ("numpy", "torch", "triton", "faiss", "sklearn")

SCALE: int = 1 << 15
MAX_PROBABILITIES: int = 64
MAX_MEASURE_DATA_LENGTH: int = 130
MAX_WITNESS_DATA_LENGTH: int = 132

CLA: int = 0x80
INS_INFO: int = 0x01
INS_MEASURE: int = 0x02
INS_KLOSTER_WITNESS: int = 0x03

SUCCESS: int = 0x9000
SW_SUCCESS: int = 0x9000
SW_WRONG_LENGTH: int = 0x6700
SW_DATA_INVALID: int = 0x6984
SW_INCORRECT_P1P2: int = 0x6A86
SW_INS_NOT_SUPPORTED: int = 0x6D00
SW_CLA_NOT_SUPPORTED: int = 0x6E00

APPLET_AID: str = "F24E75636C6964655A6F6501"
INFO_PAYLOAD: bytes = bytes((
    1,
    MAX_PROBABILITIES,
    0x5A, 0x4F, 0x45, 0x2F, 0x4E, 0x55,
    0x43, 0x4C, 0x49, 0x44, 0x45,
    1,
))


def detect_heavy_ml_imports(extra_banned: Sequence[str] = ()) -> list[str]:
    """Return any banned heavy ML modules currently loaded in `sys.modules`."""
    banned = tuple(BANNED_HEAVY_MODULES) + tuple(extra_banned)
    return [name for name in banned if name in sys.modules]


def assert_no_heavy_ml_imports(extra_banned: Sequence[str] = ()) -> bool:
    """Hard import-ban guard for pure-stdlib edge runtime (`VmRSS <= 45 MiB`)."""
    offending = detect_heavy_ml_imports(extra_banned=extra_banned)
    if offending:
        joined = ", ".join(offending)
        raise RuntimeError(
            f"Hard import ban violated in tiny_zoe_cell runtime: loaded [{joined}]"
        )
    return True


def square_q15(value: int) -> int:
    """Exact Java Card Classic short-only Q0.15 squaring matching ZoeCard.squareQ15."""
    if isinstance(value, bool) or not isinstance(value, int) or not (0 <= value <= SCALE):
        raise ValueError(f"Q0.15 value must be an integer in [0, {SCALE}], got {value!r}")
    if value == SCALE:
        return SCALE
    a = value >> 10
    b = (value >> 5) & 0x1F
    c = value & 0x1F
    t0 = (c * c) >> 5
    t1 = (2 * b * c) + t0
    t2 = (b * b) + (2 * a * c) + (t1 >> 5)
    return ((a * a) << 5) + (2 * a * b) + (t2 >> 5)


def _validate_distribution_float(probabilities: Iterable[float]) -> list[float]:
    values = list(probabilities)
    if not 1 <= len(values) <= MAX_PROBABILITIES:
        raise ValueError("distribution must contain 1 to 64 probabilities")
    out: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("probabilities must be finite numeric values between 0 and 1")
        fv = float(value)
        if not math.isfinite(fv) or not (0.0 <= fv <= 1.0):
            raise ValueError("probabilities must be finite values between 0 and 1")
        out.append(fv)
    if abs(math.fsum(out) - 1.0) > 1e-8:
        raise ValueError("probabilities must sum to 1 within 1e-8")
    return out


def _validate_threshold_float(tau: float, name: str = "tau") -> float:
    if isinstance(tau, bool) or not isinstance(tau, (int, float)):
        raise ValueError(f"{name} must be a finite probability between 0 and 1")
    fv = float(tau)
    if not math.isfinite(fv) or not (0.0 <= fv <= 1.0):
        raise ValueError(f"{name} must be a finite probability between 0 and 1")
    return fv


def _quantize_distribution(probabilities: Iterable[float]) -> tuple[int, ...]:
    values = _validate_distribution_float(probabilities)
    scaled = [Fraction(str(value)) * SCALE for value in values]
    units = [value.numerator // value.denominator for value in scaled]
    remainder = SCALE - sum(units)
    order = sorted(range(len(values)), key=lambda index: (units[index] - scaled[index], index))
    for index in order[:remainder]:
        units[index] += 1
    return tuple(units)


def _quantize_threshold(tau: float, name: str = "tau") -> int:
    fv = _validate_threshold_float(tau, name)
    return round(Fraction(str(fv)) * SCALE)


def kloster_accessible_volume(probabilities: Sequence[float], tau: float) -> int:
    """Exact strict superlevel count A_tau(p) = sum 1[p_i > tau] via kloster_calculus."""
    probs = _validate_distribution_float(probabilities)
    t = _validate_threshold_float(tau, "tau")
    if t >= 1.0:
        return 0
    if _kc is not None:
        return int(_kc.accessible_volume(probs, t))
    return sum(1 for p in probs if p > t)


def kloster_bandpass(probabilities: Sequence[float], tau_min: float, tau_max: float) -> float:
    """Exact layer-cake bandpass integral K_band(p; tau_min, tau_max) = int_{tau_min}^{tau_max} A_tau(p) dtau."""
    probs = _validate_distribution_float(probabilities)
    t_min = _validate_threshold_float(tau_min, "tau_min")
    t_max = _validate_threshold_float(tau_max, "tau_max")
    if t_min > t_max:
        raise ValueError("tau_min must be less than or equal to tau_max")
    if _kc is not None:
        return float(_kc.kloster_functional_knot(probs, lambda u: max(0.0, min(u, t_max) - t_min)))
    return math.fsum(max(0.0, min(p, t_max) - t_min) for p in probs)


def m2_collision_energy(probabilities: Sequence[float]) -> float:
    """Exact collision energy M_2(p) = sum p_i^2 via sorted-knot quadrature."""
    probs = _validate_distribution_float(probabilities)
    if _kc is not None:
        return float(_kc.kloster_functional_knot(probs, lambda u: u * u))
    return math.fsum(p * p for p in probs)


def m2_collision_norm(probabilities: Sequence[float]) -> float:
    """Exact L2 collision norm M_2^(1/2)(p) = sqrt(sum p_i^2) via kloster_calculus."""
    return math.sqrt(max(0.0, m2_collision_energy(probabilities)))


def m4_quartic_norm(probabilities: Sequence[float]) -> float:
    """Exact 1-Lipschitz L4 sharpness norm M_4^(1/4)(p) = ||p||_4 via kloster_calculus."""
    probs = _validate_distribution_float(probabilities)
    if _kc is not None:
        return float(_kc.m4_lipschitz_norm(probs))
    s = math.fsum((p * p) * (p * p) for p in probs)
    return 0.0 if s <= 0.0 else s ** 0.25


@dataclass(frozen=True)
class CardInfo:
    protocol_version: int
    max_probabilities: int
    identifier: str
    encoding_version: int


@dataclass(frozen=True)
class EncodedMeasurement:
    tau: int
    probabilities: tuple[int, ...]
    apdu: bytes

    @property
    def accessible(self) -> int:
        return sum(probability > self.tau for probability in self.probabilities)


@dataclass(frozen=True)
class Measurement:
    accessible: int
    complement: int
    vocabulary_size: int
    tau: int


@dataclass(frozen=True)
class EncodedKlosterWitness:
    tau_min: int
    tau_max: int
    probabilities: tuple[int, ...]
    apdu: bytes

    @property
    def a_min(self) -> int:
        return sum(probability > self.tau_min for probability in self.probabilities)

    @property
    def a_max(self) -> int:
        return sum(probability > self.tau_max for probability in self.probabilities)

    @property
    def k_band_q15(self) -> int:
        total = 0
        for probability in self.probabilities:
            if probability > self.tau_min:
                capped = self.tau_max if probability > self.tau_max else probability
                total += capped - self.tau_min
        return total

    @property
    def m2_q15(self) -> int:
        return sum(square_q15(probability) for probability in self.probabilities)


@dataclass(frozen=True)
class KlosterWitness:
    a_min: int
    a_max: int
    k_band_q15: int
    m2_q15: int

    @property
    def k_band(self) -> float:
        return self.k_band_q15 / SCALE

    @property
    def m2(self) -> float:
        return self.m2_q15 / SCALE

    @property
    def m2_sqrt(self) -> float:
        return math.sqrt(self.m2)


@dataclass(frozen=True)
class ParityCheckReport:
    vocabulary_size: int
    tau_min: float
    tau_max: float
    a_min_float: int
    a_min_q15: int
    a_max_float: int
    a_max_q15: int
    k_band_float: float
    k_band_q15_float: float
    k_band_abs_err: float
    k_band_bound: float
    m2_energy_float: float
    m2_q15_float: float
    m2_abs_err: float
    m2_bound: float
    m2_norm_float: float
    m2_q15_sqrt: float
    m4_quartic_float: float
    parity_ok: bool
    kloster_calculus_attached: bool
    apdu_request_hex: str
    apdu_response_hex: str
    epistemic_firewall: str = EPISTEMIC_FIREWALL
    advisory_only: bool = True

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["organization"] = ORGANIZATION
        payload["constitutional_invariants"] = dict(CONSTITUTIONAL_INVARIANTS)
        payload["measurement_only"] = True
        return payload


def encode_info() -> bytes:
    return bytes((CLA, INS_INFO, 0, 0))


def decode_info(response: bytes) -> CardInfo:
    if len(response) != len(INFO_PAYLOAD) + 2:
        raise ValueError("an info response contains fourteen data bytes and two status bytes")
    status = int.from_bytes(response[-2:], "big")
    if status != SUCCESS:
        raise ValueError(f"card returned status 0x{status:04x}")
    data = response[:-2]
    return CardInfo(
        protocol_version=data[0],
        max_probabilities=data[1],
        identifier=data[2:13].decode("ascii"),
        encoding_version=data[13],
    )


def encode_measure(probabilities: Iterable[float], tau: float) -> EncodedMeasurement:
    units = _quantize_distribution(probabilities)
    threshold = _quantize_threshold(tau, "tau")
    payload = threshold.to_bytes(2, "big") + b"".join(value.to_bytes(2, "big") for value in units)
    command = bytes((CLA, INS_MEASURE, 0, 0, len(payload))) + payload
    return EncodedMeasurement(threshold, units, command)


def decode_measure(response: bytes) -> Measurement:
    if len(response) != 10:
        raise ValueError("a measurement response contains eight data bytes and two status bytes")
    status = int.from_bytes(response[-2:], "big")
    if status != SUCCESS:
        raise ValueError(f"card returned status 0x{status:04x}")
    accessible, complement, size, tau = struct.unpack(">4H", response[:8])
    if not 1 <= size <= MAX_PROBABILITIES or accessible + complement != size:
        raise ValueError("card returned inconsistent counts")
    if tau > SCALE:
        raise ValueError("card returned an invalid threshold")
    return Measurement(accessible, complement, size, tau)


encode = encode_measure
decode = decode_measure


def encode_witness(
    probabilities: Iterable[float],
    tau_min: float,
    tau_max: float,
) -> EncodedKlosterWitness:
    units = _quantize_distribution(probabilities)
    f_min = _validate_threshold_float(tau_min, "tau_min")
    f_max = _validate_threshold_float(tau_max, "tau_max")
    if f_min > f_max:
        raise ValueError("tau_min must be less than or equal to tau_max")
    q_min = round(Fraction(str(f_min)) * SCALE)
    q_max = round(Fraction(str(f_max)) * SCALE)
    payload = (
        q_min.to_bytes(2, "big")
        + q_max.to_bytes(2, "big")
        + b"".join(value.to_bytes(2, "big") for value in units)
    )
    command = bytes((CLA, INS_KLOSTER_WITNESS, 0, 0, len(payload))) + payload
    return EncodedKlosterWitness(q_min, q_max, units, command)


def decode_witness(response: bytes) -> KlosterWitness:
    if len(response) != 10:
        raise ValueError("a witness response contains eight data bytes and two status bytes")
    status = int.from_bytes(response[-2:], "big")
    if status != SUCCESS:
        raise ValueError(f"card returned status 0x{status:04x}")
    a_min, a_max, k_band_q15, m2_q15 = struct.unpack(">4H", response[:8])
    if a_min > MAX_PROBABILITIES or a_max > a_min:
        raise ValueError("card returned inconsistent witness counts")
    if k_band_q15 > SCALE or m2_q15 > SCALE:
        raise ValueError("card returned out-of-range Q0.15 witness values")
    return KlosterWitness(a_min, a_max, k_band_q15, m2_q15)


class TinyZoeSimulator:
    """Stateless pure-stdlib byte-for-byte state machine matching ZoeCard.java."""

    @staticmethod
    def _sw(code: int) -> bytes:
        return code.to_bytes(2, "big")

    @staticmethod
    def _parse_incoming(apdu: bytes) -> bytes | None:
        length = len(apdu)
        if length == 4 or length == 5:
            return b""
        lc = apdu[4]
        if length == 5 + lc or length == 6 + lc:
            return apdu[5 : 5 + lc]
        return None

    def transmit(self, apdu: bytes) -> bytes:
        if not isinstance(apdu, (bytes, bytearray)) or len(apdu) < 4:
            return self._sw(SW_WRONG_LENGTH)
        raw = bytes(apdu)
        cla, ins, p1, p2 = raw[0], raw[1], raw[2], raw[3]
        if cla != CLA:
            return self._sw(SW_CLA_NOT_SUPPORTED)
        if p1 != 0 or p2 != 0:
            return self._sw(SW_INCORRECT_P1P2)
        if ins == INS_INFO:
            return self._handle_info(raw)
        if ins == INS_MEASURE:
            return self._handle_measure(raw)
        if ins == INS_KLOSTER_WITNESS:
            return self._handle_witness(raw)
        return self._sw(SW_INS_NOT_SUPPORTED)

    def _handle_info(self, apdu: bytes) -> bytes:
        cdata = self._parse_incoming(apdu)
        if cdata is None or len(cdata) != 0:
            return self._sw(SW_WRONG_LENGTH)
        return INFO_PAYLOAD + self._sw(SW_SUCCESS)

    def _handle_measure(self, apdu: bytes) -> bytes:
        cdata = self._parse_incoming(apdu)
        if cdata is None:
            return self._sw(SW_WRONG_LENGTH)
        length = len(cdata)
        if length < 4 or length > MAX_MEASURE_DATA_LENGTH or (length & 1) != 0:
            return self._sw(SW_WRONG_LENGTH)
        tau = int.from_bytes(cdata[0:2], "big")
        if tau > SCALE:
            return self._sw(SW_DATA_INVALID)
        accessible = 0
        count = 0
        total = 0
        for offset in range(2, length, 2):
            probability = int.from_bytes(cdata[offset : offset + 2], "big")
            if probability > SCALE:
                return self._sw(SW_DATA_INVALID)
            total += probability
            if probability > tau:
                accessible += 1
            count += 1
        if total != SCALE:
            return self._sw(SW_DATA_INVALID)
        return struct.pack(">4H", accessible, count - accessible, count, tau) + self._sw(SW_SUCCESS)

    def _handle_witness(self, apdu: bytes) -> bytes:
        cdata = self._parse_incoming(apdu)
        if cdata is None:
            return self._sw(SW_WRONG_LENGTH)
        length = len(cdata)
        if length < 6 or length > MAX_WITNESS_DATA_LENGTH or (length & 1) != 0:
            return self._sw(SW_WRONG_LENGTH)
        tau_min = int.from_bytes(cdata[0:2], "big")
        tau_max = int.from_bytes(cdata[2:4], "big")
        if tau_min > SCALE or tau_max > SCALE or tau_min > tau_max:
            return self._sw(SW_DATA_INVALID)
        a_min = 0
        a_max = 0
        k_band_q15 = 0
        m2_q15 = 0
        remaining = SCALE
        for offset in range(4, length, 2):
            probability = int.from_bytes(cdata[offset : offset + 2], "big")
            if probability > SCALE or probability > remaining:
                return self._sw(SW_DATA_INVALID)
            remaining -= probability
            if probability > tau_min:
                a_min += 1
                capped = tau_max if probability > tau_max else probability
                k_band_q15 += capped - tau_min
            if probability > tau_max:
                a_max += 1
            m2_q15 += square_q15(probability)
        if remaining != 0:
            return self._sw(SW_DATA_INVALID)
        return struct.pack(">4H", a_min, a_max, k_band_q15, m2_q15) + self._sw(SW_SUCCESS)


class TinyZoeBridge:
    """Unified Operational Metacognition bridge for Tiny Zoe Nano-SIM Q0.15 APDUs.

    Wraps INS 0x01/0x02/0x03 encoding, decoding, exact TinyZoeSimulator execution,
    and cross-check parity against kloster_calculus under the Epistemic Firewall and
    all 8 constitutional invariants.
    """

    def __init__(self, simulator: TinyZoeSimulator | None = None) -> None:
        self.simulator: TinyZoeSimulator = simulator if simulator is not None else TinyZoeSimulator()

    @property
    def kloster_calculus_attached(self) -> bool:
        return _kc is not None

    def transmit_raw(self, apdu: bytes) -> bytes:
        return self.simulator.transmit(apdu)

    def info(self) -> dict[str, Any]:
        request = encode_info()
        response = self.simulator.transmit(request)
        parsed = decode_info(response)
        return {
            "protocol_version": parsed.protocol_version,
            "max_probabilities": parsed.max_probabilities,
            "identifier": parsed.identifier,
            "encoding_version": parsed.encoding_version,
            "applet_aid": APPLET_AID,
            "apdu_request_hex": request.hex().upper(),
            "apdu_response_hex": response.hex().upper(),
            "organization": ORGANIZATION,
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
            "measurement_only": True,
        }

    def measure(self, probabilities: Sequence[float], tau: float) -> dict[str, Any]:
        probs = _validate_distribution_float(probabilities)
        t = _validate_threshold_float(tau, "tau")
        zoe_accessible = kloster_accessible_volume(probs, t)
        encoded = encode_measure(probs, t)
        response = self.simulator.transmit(encoded.apdu)
        decoded = decode_measure(response)
        return {
            "vocabulary_size": decoded.vocabulary_size,
            "tau": t,
            "tau_q15": decoded.tau,
            "zoe_accessible": zoe_accessible,
            "zoe_complement": len(probs) - zoe_accessible,
            "tiny_accessible": decoded.accessible,
            "tiny_complement": decoded.complement,
            "quantization_changed": (
                zoe_accessible != decoded.accessible
                or decoded.tau != int(t * SCALE)
            ),
            "apdu_request_hex": encoded.apdu.hex().upper(),
            "apdu_response_hex": response.hex().upper(),
            "organization": ORGANIZATION,
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
            "measurement_only": True,
        }

    def verify_parity(
        self,
        probabilities: Sequence[float],
        tau_min: float,
        tau_max: float,
        *,
        max_k_band_err: float | None = None,
        max_m2_err: float | None = None,
    ) -> ParityCheckReport:
        probs = _validate_distribution_float(probabilities)
        t_min = _validate_threshold_float(tau_min, "tau_min")
        t_max = _validate_threshold_float(tau_max, "tau_max")
        if t_min > t_max:
            raise ValueError("tau_min must be less than or equal to tau_max")

        encoded = encode_witness(probs, t_min, t_max)
        response = self.simulator.transmit(encoded.apdu)
        witness = decode_witness(response)

        a_min_float = kloster_accessible_volume(probs, t_min)
        a_max_float = kloster_accessible_volume(probs, t_max)
        k_band_float = kloster_bandpass(probs, t_min, t_max)
        m2_energy_float = m2_collision_energy(probs)
        m2_norm_float = math.sqrt(max(0.0, m2_energy_float))
        m4_float = m4_quartic_norm(probs)

        k_band_err = abs(witness.k_band - k_band_float)
        m2_err = abs(witness.m2 - m2_energy_float)
        k_bound = float(max_k_band_err) if max_k_band_err is not None else (len(probs) + 1) / float(SCALE)
        m2_bound = float(max_m2_err) if max_m2_err is not None else (len(probs) + 2) / float(SCALE)
        parity_ok = (k_band_err <= k_bound) and (m2_err <= m2_bound)

        return ParityCheckReport(
            vocabulary_size=len(probs),
            tau_min=t_min,
            tau_max=t_max,
            a_min_float=a_min_float,
            a_min_q15=witness.a_min,
            a_max_float=a_max_float,
            a_max_q15=witness.a_max,
            k_band_float=k_band_float,
            k_band_q15_float=witness.k_band,
            k_band_abs_err=k_band_err,
            k_band_bound=k_bound,
            m2_energy_float=m2_energy_float,
            m2_q15_float=witness.m2,
            m2_abs_err=m2_err,
            m2_bound=m2_bound,
            m2_norm_float=m2_norm_float,
            m2_q15_sqrt=witness.m2_sqrt,
            m4_quartic_float=m4_float,
            parity_ok=parity_ok,
            kloster_calculus_attached=self.kloster_calculus_attached,
            apdu_request_hex=encoded.apdu.hex().upper(),
            apdu_response_hex=response.hex().upper(),
        )

    def kloster_witness(
        self,
        probabilities: Sequence[float],
        tau_min: float,
        tau_max: float,
    ) -> dict[str, Any]:
        report = self.verify_parity(probabilities, tau_min, tau_max)
        encoded = encode_witness(probabilities, tau_min, tau_max)
        payload = report.to_dict()
        payload["tau_min_q15"] = encoded.tau_min
        payload["tau_max_q15"] = encoded.tau_max
        payload["k_band_q15"] = encoded.k_band_q15
        payload["m2_q15"] = encoded.m2_q15
        return payload

    def evaluate_full_packet(
        self,
        probabilities: Sequence[float],
        tau: float,
        tau_max: float = 0.25,
    ) -> dict[str, Any]:
        t_min = _validate_threshold_float(tau, "tau")
        t_max = _validate_threshold_float(tau_max, "tau_max")
        eff_tau_max = max(t_min, t_max)
        return {
            "info": self.info(),
            "measure": self.measure(probabilities, t_min),
            "kloster_witness": self.kloster_witness(probabilities, t_min, eff_tau_max),
            "organization": ORGANIZATION,
            "epistemic_firewall": EPISTEMIC_FIREWALL,
            "constitutional_invariants": dict(CONSTITUTIONAL_INVARIANTS),
            "measurement_only": True,
        }


__all__ = [
    "APPLET_AID",
    "BANNED_HEAVY_MODULES",
    "CLA",
    "CONSTITUTIONAL_INVARIANTS",
    "CardInfo",
    "EPISTEMIC_FIREWALL",
    "EncodedKlosterWitness",
    "EncodedMeasurement",
    "INFO_PAYLOAD",
    "INS_INFO",
    "INS_KLOSTER_WITNESS",
    "INS_MEASURE",
    "KlosterWitness",
    "MAX_MEASURE_DATA_LENGTH",
    "MAX_PROBABILITIES",
    "MAX_WITNESS_DATA_LENGTH",
    "Measurement",
    "ORGANIZATION",
    "ParityCheckReport",
    "SCALE",
    "SUCCESS",
    "SW_CLA_NOT_SUPPORTED",
    "SW_DATA_INVALID",
    "SW_INCORRECT_P1P2",
    "SW_INS_NOT_SUPPORTED",
    "SW_SUCCESS",
    "SW_WRONG_LENGTH",
    "TinyZoeBridge",
    "TinyZoeSimulator",
    "assert_no_heavy_ml_imports",
    "decode",
    "decode_info",
    "decode_measure",
    "decode_witness",
    "detect_heavy_ml_imports",
    "encode",
    "encode_info",
    "encode_measure",
    "encode_witness",
    "kloster_accessible_volume",
    "kloster_bandpass",
    "m2_collision_energy",
    "m2_collision_norm",
    "m4_quartic_norm",
    "square_q15",
]
