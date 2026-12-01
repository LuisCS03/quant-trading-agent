"""Indicadores técnicos estándar: medias móviles, RSI, volatilidad y rango de 52 semanas."""
from dataclasses import dataclass

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """RSI de Wilder (0-100). >70 suele leerse como sobrecompra y <30 como sobreventa."""
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.where(loss != 0, 100.0).where(gain.notna())


def compute_technicals(df: pd.DataFrame) -> pd.DataFrame:
    """Serie de precio con SMA 50/200, RSI 14 y volatilidad anualizada a 30 días."""
    close = df["Close"]
    out = pd.DataFrame(index=df.index)
    out["Close"] = close
    out["sma50"] = close.rolling(50).mean()
    out["sma200"] = close.rolling(200).mean()
    out["rsi"] = rsi(close)
    out["vol30"] = close.pct_change().rolling(30).std() * np.sqrt(TRADING_DAYS)
    return out


@dataclass(frozen=True)
class Snapshot:
    price: float
    change_1d: float
    high_52w: float
    low_52w: float
    from_high_52w: float          # caída desde el máximo de 52 semanas (0.20 = -20%)
    sma50: float
    sma200: float
    rsi: float
    vol30: float
    volume_ratio: float           # volumen de hoy ÷ promedio de 50 días
    trend: str                    # Alcista / Bajista / Mixta / Sin datos
    momentum: str                 # Sobrecompra / Sobreventa / Neutral / Sin datos


def trend_label(price: float, sma50: float, sma200: float) -> str:
    if np.isnan(sma200) or np.isnan(sma50):
        return "Sin datos"
    if price > sma200 and sma50 > sma200:
        return "Alcista"
    if price < sma200 and sma50 < sma200:
        return "Bajista"
    return "Mixta"


def momentum_label(value: float) -> str:
    if np.isnan(value):
        return "Sin datos"
    return "Sobrecompra" if value >= 70 else "Sobreventa" if value <= 30 else "Neutral"


def snapshot(df: pd.DataFrame) -> Snapshot:
    """Resumen de la última sesión con las medidas más usadas."""
    t = compute_technicals(df)
    price = float(df["Close"].iloc[-1])
    last_year = df.iloc[-TRADING_DAYS:]
    high_52, low_52 = float(last_year["High"].max()), float(last_year["Low"].min())
    avg_vol = float(df["Volume"].iloc[-50:].mean())
    sma50, sma200 = float(t["sma50"].iloc[-1]), float(t["sma200"].iloc[-1])
    rsi_now = float(t["rsi"].iloc[-1]) if pd.notna(t["rsi"].iloc[-1]) else float("nan")
    return Snapshot(
        price=price,
        change_1d=price / float(df["Close"].iloc[-2]) - 1,
        high_52w=high_52, low_52w=low_52,
        from_high_52w=1 - price / high_52,
        sma50=sma50, sma200=sma200, rsi=rsi_now,
        vol30=float(t["vol30"].iloc[-1]),
        volume_ratio=float(df["Volume"].iloc[-1]) / avg_vol if avg_vol else float("nan"),
        trend=trend_label(price, sma50, sma200),
        momentum=momentum_label(rsi_now),
    )
