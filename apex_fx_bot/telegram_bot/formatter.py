"""
Telegram message templates - clean HTML, structured.
"""
from __future__ import annotations

from apex_fx_bot.database.models import Signal


def _emoji(direction: str) -> str:
    return "🟢" if direction == "BUY" else "🔴"


def _arrow(direction: str) -> str:
    return "📈" if direction == "BUY" else "📉"


def format_signal(sig: Signal) -> str:
    direction = sig.direction.value if hasattr(sig.direction, "value") else str(sig.direction)
    e = _emoji(direction); a = _arrow(direction)
    pip_digits = 5 if "JPY" not in sig.symbol and sig.symbol not in ("XAUUSD", "US30", "NAS100", "SPX500") else 3
    if sig.symbol in ("XAUUSD",):
        pip_digits = 2
    if sig.symbol in ("US30", "NAS100", "SPX500"):
        pip_digits = 1
    fmt = f"{{:.{pip_digits}f}}"

    rows = [
        f"<b>{e} APEX FX SIGNAL  {a}</b>",
        f"<b>━━━━━━━━━━━━━━━━━━━</b>",
        f"<b>Pair:</b>        <code>{sig.symbol}</code>",
        f"<b>Direction:</b>   <code>{direction} {sig.order_type}</code>",
        f"<b>Entry:</b>       <code>{fmt.format(sig.entry)}</code>",
        f"<b>Stop Loss:</b>   <code>{fmt.format(sig.stop_loss)}</code>",
        f"<b>Take Profit:</b> <code>{fmt.format(sig.take_profit)}</code>",
        f"<b>━━━━━━━━━━━━━━━━━━━</b>",
        f"<b>Lot Size:</b>    <code>{sig.lot_size:.2f}</code>",
        f"<b>Risk:</b>        <code>${sig.risk_usd:.2f}</code>",
        f"<b>RR:</b>          <code>1:{sig.rr_ratio:.2f}</code>",
        f"<b>Confidence:</b>  <code>{sig.confidence}/100</code>",
        f"<b>Session:</b>     <code>{sig.session}</code>",
        f"<b>━━━━━━━━━━━━━━━━━━━</b>",
        f"<b>📋 Reasoning</b>",
        f"<pre>{sig.reasoning}</pre>",
        f"<i>⚠️ Risk management is your responsibility. Educational signal.</i>",
    ]
    return "\n".join(rows)


def format_trade_update(sig: Signal, message: str) -> str:
    direction = sig.direction.value if hasattr(sig.direction, "value") else str(sig.direction)
    return (
        f"<b>🔔 Trade Update — {sig.symbol} ({direction})</b>\n"
        f"<i>Signal #{sig.id}</i>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"{message}\n"
        f"<b>Entry:</b> <code>{sig.entry}</code>  "
        f"<b>SL:</b> <code>{sig.stop_loss}</code>  "
        f"<b>TP:</b> <code>{sig.take_profit}</code>"
    )


def format_alert(title: str, body: str) -> str:
    return f"<b>⚠️ {title}</b>\n{body}"
