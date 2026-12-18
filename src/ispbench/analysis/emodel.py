"""Call quality from latency, jitter and loss: a simplified E-model (ITU-T G.107).

The E-model rates a voice connection with a factor R from 0 to 100, which maps to the familiar
MOS from 1 to 5. The simplification by Cole and Rosenbluth (2001) keeps the two terms a network
measurement can feed: the delay impairment (Id) and the loss impairment (Ie,eff), for a G.711 codec
with packet loss concealment. Video calls use other codecs, but their sensitivity to delay and loss
follows the same shape, so the number works as a comparison between connections, not as a
promise of quality.

- One-way delay: half the round trip, plus a jitter buffer of twice the jitter, plus 20 ms of
  packetization.
- Loss: random loss, Bpl = 25.1 (G.711 with concealment, G.113 Appendix I).
"""

from __future__ import annotations

R0 = 93.2
"""Default R with no impairment (G.107)."""
CODEC_DELAY_MS = 20.0
BPL = 25.1


def r_factor(rtt_ms: float, jitter_ms: float, loss_pct: float) -> float:
    delay = rtt_ms / 2 + 2 * jitter_ms + CODEC_DELAY_MS
    impairment_delay = 0.024 * delay + (0.11 * (delay - 177.3) if delay > 177.3 else 0.0)
    loss = max(0.0, min(100.0, loss_pct))
    impairment_loss = 95 * loss / (loss + BPL)  # Ie = 0 for G.711
    return R0 - impairment_delay - impairment_loss


def mos_from_r(r: float) -> float:
    if r <= 0:
        return 1.0
    if r >= 100:
        return 4.5
    return 1 + 0.035 * r + 7e-6 * r * (r - 60) * (100 - r)


def call_mos(rtt_ms: float | None, jitter_ms: float | None, loss_pct: float | None) -> float | None:
    """MOS from 1 to 5, or ``None`` when latency is unknown. A missing jitter or loss counts as
    zero only for the call score, which then reads as the best case."""
    if rtt_ms is None:
        return None
    return round(mos_from_r(r_factor(rtt_ms, jitter_ms or 0.0, loss_pct or 0.0)), 2)
