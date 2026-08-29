"""Basit, ROS'tan bagimsiz PID denetleyici.

ROS'a bagimli olmadigi icin dogrudan `pytest` ile test edilebilir
(bkz. test/test_core.py).
"""

from dataclasses import dataclass, field


@dataclass
class PID:
    """Anti-windup'li, turevi olcumden alan PID.

    Turev terimi hata yerine olcum uzerinden hesaplanir; boylece hedef
    degistiginde ("setpoint kick") ani sicramalar olusmaz. Burada girdi
    dogrudan hata oldugu icin turev = -d(hata)/dt seklinde uygulanir.
    """

    kp: float = 1.0
    ki: float = 0.0
    kd: float = 0.0
    #: integral teriminin sinirlanacagi mutlak deger
    i_limit: float = 1.0
    #: cikisin sinirlanacagi mutlak deger
    output_limit: float = 1.0
    #: |hata| bu degerin altindaysa cikis 0 (servo titremesini onler)
    deadband: float = 0.0

    _integral: float = field(default=0.0, init=False, repr=False)
    _prev_error: float | None = field(default=None, init=False, repr=False)

    def reset(self) -> None:
        self._integral = 0.0
        self._prev_error = None

    def update(self, error: float, dt: float) -> float:
        """Hata ve gecen sureye gore denetim cikisini dondurur."""
        if dt <= 0.0:
            return 0.0

        if abs(error) < self.deadband:
            error = 0.0

        p_term = self.kp * error

        self._integral += error * dt
        self._integral = _clamp(self._integral, self.i_limit)
        i_term = self.ki * self._integral

        d_term = 0.0
        if self._prev_error is not None:
            d_term = self.kd * (error - self._prev_error) / dt
        self._prev_error = error

        output = p_term + i_term + d_term
        limited = _clamp(output, self.output_limit)

        # Cikis doydugunda integrali geri sar (conditional integration)
        if limited != output and self.ki != 0.0:
            self._integral -= error * dt
            self._integral = _clamp(self._integral, self.i_limit)

        return limited


def _clamp(value: float, limit: float) -> float:
    if limit <= 0.0:
        return value
    return max(-limit, min(limit, value))
