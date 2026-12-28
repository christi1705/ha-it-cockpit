"""Zufällige Abrufzeiten, je Tag einmal ausgelost und gespeichert."""
import json
import random
from datetime import datetime, time, timedelta


class Schedule:
    def __init__(self, path, times, jitter, tz):
        self.path, self.times, self.jitter, self.tz = path, sorted(set(times)), jitter, tz
        self.plan = {}
        try:
            with open(path, encoding="utf-8") as f:
                saved = json.load(f)
            if saved["times"] == self.times and saved["jitter"] == jitter:
                self.plan = saved["plan"]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _day(self, day):
        key = day.isoformat()
        if key not in self.plan:
            slots = []
            for t in self.times:
                base = datetime.combine(day, time.fromisoformat(t), self.tz)
                shift = random.randint(-self.jitter * 60, self.jitter * 60)
                slots.append((base + timedelta(seconds=shift)).isoformat())
            self.plan[key] = sorted(slots)
            self.plan = dict(sorted(self.plan.items())[-5:])
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"times": self.times, "jitter": self.jitter, "plan": self.plan}, f)
        return [datetime.fromisoformat(s) for s in self.plan[key]]

    def next(self, now):
        for offset in range(-1, 3):
            for slot in self._day(now.date() + timedelta(days=offset)):
                if slot > now:
                    return slot
        raise ValueError("Keine Uhrzeiten eingestellt.")
