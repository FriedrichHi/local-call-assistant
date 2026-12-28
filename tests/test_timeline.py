"""An hour of two imperfect sound devices, simulated: do both sides stay on the clock?"""

import pytest

np = pytest.importorskip("numpy")

from local_call_assistant.recording.timeline import RATE, Timeline  # noqa: E402

PIECE = 320  # 20 ms
FILLER = 1   # what a silent device delivers here, so that silence we add (0) can be told apart
MARK = 30_000


def simulate(seconds: float, *, ppm=(0, 0), jitter=0.03, quiet=((), ()), stalls=(), marks=(),
             ends=(None, None), seed=1, stalled=(0, 1), filler=FILLER):
    """Run both devices through a Timeline as the recorder would.

    ppm: how much faster each device's clock runs. quiet: spans in which a device
    delivers nothing. stalls: spans in which the computer is too busy; everything
    arrives at their end. marks: true times of a click that both sides hear.
    """
    random = np.random.default_rng(seed)
    timeline, arrivals = Timeline(0.0), []
    for side, name in enumerate(Timeline.SIDES):
        duration = PIECE / (RATE * (1 + ppm[side] * 1e-6))
        captured = (np.arange(int((ends[side] or seconds) / duration)) + 1) * duration
        arrived = captured + 0.01 + random.exponential(jitter / 3, len(captured)).clip(0, jitter)
        for begin, end in stalls if side in stalled else ():
            arrived = np.where((arrived > begin) & (arrived < end), end, arrived)
        for end, at in zip(captured, np.maximum.accumulate(arrived)):
            start = end - duration
            if any(a <= start < b for a, b in quiet[side]):
                continue
            samples = np.full(PIECE, filler, np.int16)
            for mark in marks:
                if start <= mark < end:
                    samples[int((mark - start) / duration * PIECE)] = MARK
            arrivals.append((at, side, name, samples))
    arrivals.sort(key=lambda a: a[:2])
    out, now, index = [], 0.0, 0
    while now < seconds:
        now = min(now + 0.1, seconds)
        while index < len(arrivals) and arrivals[index][0] <= now:
            at, _, name, samples = arrivals[index]
            timeline.add(name, samples, at)
            index += 1
        out.append(timeline.take(now))
    out.append(timeline.finish(now))
    return np.frombuffer(b"".join(out), "<i2").reshape(-1, 2)


def offsets(audio, marks) -> list[list[float]]:
    """How far each side's clicks are from their true times, in milliseconds."""
    found = [np.flatnonzero(audio[:, side] == MARK) for side in (0, 1)]
    for side in found:
        assert len(side) >= len(marks), "a click was lost"
    nearest = [[side[np.abs(side / RATE - m).argmin()] / RATE - m for m in marks] for side in found]
    return [[offset * 1000 for offset in side] for side in nearest]


@pytest.mark.parametrize("ppm", [(200, -200), (-200, 200), (0, 0)])
def test_an_hour_stays_within_a_tenth_of_a_second(ppm: tuple[int, int]) -> None:
    marks = (1, 900, 1800, 2700, 3590)
    audio = simulate(3600, ppm=ppm, marks=marks,
                     quiet=((), ((100, 160), (700, 700.4), (2000, 2600))))
    assert abs(len(audio) / RATE - 3600) < 0.1
    microphone, computer = offsets(audio, marks)
    assert max(map(abs, microphone + computer)) < 100
    assert max(abs(m - c) for m, c in zip(microphone, computer)) < 100


@pytest.mark.parametrize("jitter", [0.0, 0.03, 0.09])
def test_late_delivery_alone_adds_no_silence(jitter: float) -> None:
    audio = simulate(300, jitter=jitter)
    assert (audio[:-RATE // 4] != 0).all()


def test_a_busy_computer_adds_no_silence_either() -> None:
    marks = (49, 51, 99.5, 101, 290)
    audio = simulate(300, stalls=((50, 50.6), (100, 101.8)), marks=marks)
    assert (audio[:-RATE // 4] != 0).all()
    assert max(map(abs, sum(offsets(audio, marks), []))) < 100


def test_audio_is_kept_even_when_the_guess_was_wrong() -> None:
    # Longer than the timeline looks ahead: it has to assume a gap, and is then late.
    audio = simulate(300, stalls=((100, 105),), jitter=0.0, filler=2_000)
    kept = (audio != 0).sum(axis=0) / RATE
    assert (abs(kept - 300) < 0.7).all()  # only the drift correction, never a lost piece


def test_a_side_that_fell_behind_catches_up_in_the_next_silence() -> None:
    marks = (50, 101, 140, 290)
    audio = simulate(300, stalls=((100, 105),), stalled=(1,), marks=marks)
    microphone, computer = offsets(audio, marks)
    assert max(map(abs, microphone)) < 100
    assert abs(computer[0]) < 100 and max(map(abs, computer[2:])) < 100


def test_one_device_ending_leaves_the_other_side_complete() -> None:
    marks = (10, 50)
    audio = simulate(120, ends=(None, 60), marks=marks)
    assert len(audio) == 120 * RATE
    assert (audio[61 * RATE:, 1] == 0).all()
    assert (audio[:-RATE // 4, 0] != 0).all()


def test_a_device_that_never_delivers_is_silence() -> None:
    timeline = Timeline(5.0)
    timeline.add("microphone", np.full(RATE, 7, np.int16), 6.0)
    audio = np.frombuffer(timeline.finish(6.0), "<i2").reshape(-1, 2)
    assert len(audio) == RATE and (audio[:, 0] == 7).all() and (audio[:, 1] == 0).all()
    assert Timeline(0.0).take(1.0) == b"" and Timeline(0.0).finish(0.0) == b""


def test_a_gap_is_kept_when_everything_is_placed_in_one_step() -> None:
    timeline, second = Timeline(0.0), np.full(RATE, 9_000, np.int16)
    timeline.add("microphone", second, 1.0)
    timeline.add("microphone", second, 5.0)  # nothing arrived for three seconds in between
    audio = np.frombuffer(timeline.take(10.0), "<i2").reshape(-1, 2)[:, 0]
    heard = audio.reshape(-1, RATE).mean(axis=1)
    assert heard.tolist() == [9_000, 0, 0, 0, 9_000, 0, 0, 0]


def test_short_gaps_at_changes_do_not_accumulate_or_move_the_other_side() -> None:
    timeline = Timeline(0)
    block = np.full(RATE // 10, MARK, np.int16)
    for i in range(10):
        timeline.add("computer", block, (2*i+1)/10)
        timeline.add("computer", block, (2*i+2)/10)
        timeline.add("microphone", block, (2*i+1)/10)
        timeline.change("microphone", (2*i+1.5)/10)
    audio = np.frombuffer(timeline.finish(2), "<i2").reshape(-1, 2)
    assert (audio[:, 1] == MARK).all()
    assert np.array_equal(audio[:, 0], np.tile(np.r_[block, block * 0], 10))


def test_first_buffer_straddling_change_only_keeps_new_part() -> None:
    timeline = Timeline(0)
    timeline.add("microphone", np.full(320, 1000, np.int16), 0.02)
    timeline.change("microphone", 0.02)
    timeline.add("microphone", np.repeat([2000, 3000], 160).astype(np.int16), 0.03)
    audio = np.frombuffer(timeline.finish(0.03), "<i2").reshape(-1, 2)
    assert np.array_equal(audio[:, 0], np.repeat([1000, 3000], [320, 160]))
