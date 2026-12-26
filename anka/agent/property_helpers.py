# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The small generators that each property test imports: the same in Python, JavaScript and Go.

Each one draws seeded inputs, and a failing input is made smaller until nothing smaller fails.
"""

PYTHON = r'''"""Property checks with seeded inputs. A failing input is made smaller until it is the smallest.

The predicate returns True when the requirement holds for the input.
"""

import random
import string

RUNS = 200
SHRINKS = 300
ALPHABET = string.ascii_letters + string.digits + " -_.,\n\u00e9"


class Gen:
    def __init__(self, draw, shrink):
        self.draw = draw
        self.shrink = shrink


def integers(low=-1000, high=1000):
    target = 0 if low <= 0 <= high else low

    def shrink(value):
        for item in (target, (value + target) // 2, value - 1 if value > target else value + 1):
            if abs(item - target) < abs(value - target):
                yield item

    return Gen(lambda rng: rng.randint(low, high), shrink)


def floats(low=-1000.0, high=1000.0):
    target = 0.0 if low <= 0.0 <= high else low

    def shrink(value):
        for item in (target, float(int(value)), value / 2):
            if abs(item - target) < abs(value - target):
                yield item

    return Gen(lambda rng: rng.uniform(low, high), shrink)


def texts(max_size=20):
    def shrink(value):
        if value:
            yield ""
            yield value[: len(value) // 2]
            for index in range(len(value)):
                yield value[:index] + value[index + 1 :]

    def draw(rng):
        return "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, max_size)))

    return Gen(draw, shrink)


def lists(item, max_size=10):
    def shrink(value):
        if value:
            yield []
            yield value[: len(value) // 2]
            for index in range(len(value)):
                yield value[:index] + value[index + 1 :]
            for index, part in enumerate(value):
                for smaller in item.shrink(part):
                    yield value[:index] + [smaller] + value[index + 1 :]

    def draw(rng):
        return [item.draw(rng) for _ in range(rng.randint(0, max_size))]

    return Gen(draw, shrink)


def choices(options):
    options = list(options)
    return Gen(lambda rng: rng.choice(options), lambda value: [])


def _fails(predicate, value):
    try:
        return not predicate(value)
    except Exception:
        return True


def _smallest(gen, predicate, value):
    for _ in range(SHRINKS):
        for candidate in gen.shrink(value):
            if _fails(predicate, candidate):
                value = candidate
                break
        else:
            break
    return value


def forall(gen, predicate, runs=RUNS):
    rng = random.Random(0)
    for _ in range(runs):
        value = gen.draw(rng)
        if _fails(predicate, value):
            raise AssertionError("requirement fails for: %r" % (_smallest(gen, predicate, value),))
'''

JAVASCRIPT = r"""// Property checks with seeded inputs. A failing input is made smaller until it is the smallest.
// The predicate returns true when the requirement holds for the input.
const RUNS = 200;
const SHRINKS = 300;
const ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_.,\n";

function seeded(seed) {
  let state = seed >>> 0;
  return () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

export function integers(low = -1000, high = 1000) {
  const target = low <= 0 && high >= 0 ? 0 : low;
  const shrink = (value) =>
    [target, Math.trunc((value + target) / 2), value > target ? value - 1 : value + 1].filter(
      (item) => Math.abs(item - target) < Math.abs(value - target),
    );
  return { draw: (rng) => low + Math.floor(rng() * (high - low + 1)), shrink };
}

export function floats(low = -1000, high = 1000) {
  const target = low <= 0 && high >= 0 ? 0 : low;
  const shrink = (value) =>
    [target, Math.trunc(value), value / 2].filter(
      (item) => Math.abs(item - target) < Math.abs(value - target),
    );
  return { draw: (rng) => low + rng() * (high - low), shrink };
}

export function texts(maxSize = 20) {
  const shrink = (value) => {
    const out = [];
    if (value.length > 0) {
      out.push("", value.slice(0, Math.floor(value.length / 2)));
      for (let index = 0; index < value.length; index++) {
        out.push(value.slice(0, index) + value.slice(index + 1));
      }
    }
    return out;
  };
  const draw = (rng) => {
    const size = Math.floor(rng() * (maxSize + 1));
    let text = "";
    for (let index = 0; index < size; index++) {
      text += ALPHABET[Math.floor(rng() * ALPHABET.length)];
    }
    return text;
  };
  return { draw, shrink };
}

export function lists(item, maxSize = 10) {
  const shrink = (value) => {
    const out = [];
    if (value.length > 0) {
      out.push([], value.slice(0, Math.floor(value.length / 2)));
      for (let index = 0; index < value.length; index++) {
        out.push([...value.slice(0, index), ...value.slice(index + 1)]);
      }
      value.forEach((part, index) => {
        for (const smaller of item.shrink(part)) {
          out.push([...value.slice(0, index), smaller, ...value.slice(index + 1)]);
        }
      });
    }
    return out;
  };
  const draw = (rng) => {
    const size = Math.floor(rng() * (maxSize + 1));
    return Array.from({ length: size }, () => item.draw(rng));
  };
  return { draw, shrink };
}

export function choices(options) {
  return { draw: (rng) => options[Math.floor(rng() * options.length)], shrink: () => [] };
}

function fails(predicate, value) {
  try {
    return !predicate(value);
  } catch {
    return true;
  }
}

export function forall(gen, predicate, runs = RUNS) {
  const rng = seeded(0);
  for (let run = 0; run < runs; run++) {
    const value = gen.draw(rng);
    if (fails(predicate, value)) {
      let smallest = value;
      for (let step = 0; step < SHRINKS; step++) {
        const next = gen.shrink(smallest).find((candidate) => fails(predicate, candidate));
        if (next === undefined) break;
        smallest = next;
      }
      throw new Error(`requirement fails for: ${JSON.stringify(smallest)}`);
    }
  }
}
"""

GO = r"""// Property checks with seeded inputs. A failing input is made smaller until it is the smallest.
// The predicate returns true when the requirement holds for the input.
package anka_properties

import (
	"fmt"
	"math"
	"math/rand"
	"testing"
)

const runs = 200
const shrinks = 300
const alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_.,\n"

func abs(value int) int {
	if value < 0 {
		return -value
	}
	return value
}

// Ints checks prop for ints from low to high.
func Ints(t *testing.T, low, high int, prop func(int) bool) {
	t.Helper()
	rng := rand.New(rand.NewSource(0))
	target := 0
	if low > 0 || high < 0 {
		target = low
	}
	for run := 0; run < runs; run++ {
		value := low + rng.Intn(high-low+1)
		if prop(value) {
			continue
		}
		for step := 0; step < shrinks; step++ {
			next := value
			for _, candidate := range []int{target, (value + target) / 2, value - 1, value + 1} {
				if abs(candidate-target) < abs(value-target) && !prop(candidate) {
					next = candidate
					break
				}
			}
			if next == value {
				break
			}
			value = next
		}
		t.Fatalf("requirement fails for: %v", value)
	}
}

// Floats checks prop for floats from low to high.
func Floats(t *testing.T, low, high float64, prop func(float64) bool) {
	t.Helper()
	rng := rand.New(rand.NewSource(0))
	target := 0.0
	if low > 0 || high < 0 {
		target = low
	}
	for run := 0; run < runs; run++ {
		value := low + rng.Float64()*(high-low)
		if prop(value) {
			continue
		}
		for step := 0; step < shrinks; step++ {
			next := value
			for _, candidate := range []float64{target, math.Trunc(value), value / 2} {
				if math.Abs(candidate-target) < math.Abs(value-target) && !prop(candidate) {
					next = candidate
					break
				}
			}
			if next == value {
				break
			}
			value = next
		}
		t.Fatalf("requirement fails for: %v", value)
	}
}

// Strings checks prop for strings of up to maxSize characters.
func Strings(t *testing.T, maxSize int, prop func(string) bool) {
	t.Helper()
	rng := rand.New(rand.NewSource(0))
	for run := 0; run < runs; run++ {
		size := rng.Intn(maxSize + 1)
		bytes := make([]byte, size)
		for index := range bytes {
			bytes[index] = alphabet[rng.Intn(len(alphabet))]
		}
		value := string(bytes)
		if prop(value) {
			continue
		}
		for step := 0; step < shrinks; step++ {
			next := value
			candidates := []string{""}
			if len(value) > 1 {
				candidates = append(candidates, value[:len(value)/2])
			}
			for index := range value {
				candidates = append(candidates, value[:index]+value[index+1:])
			}
			for _, candidate := range candidates {
				if len(candidate) < len(value) && !prop(candidate) {
					next = candidate
					break
				}
			}
			if next == value {
				break
			}
			value = next
		}
		t.Fatalf("requirement fails for: %q", value)
	}
}

// IntLists checks prop for lists of up to maxSize ints from low to high.
func IntLists(t *testing.T, maxSize, low, high int, prop func([]int) bool) {
	t.Helper()
	rng := rand.New(rand.NewSource(0))
	for run := 0; run < runs; run++ {
		value := make([]int, rng.Intn(maxSize+1))
		for index := range value {
			value[index] = low + rng.Intn(high-low+1)
		}
		if prop(value) {
			continue
		}
		for step := 0; step < shrinks; step++ {
			next, found := smallerList(value, prop)
			if !found {
				break
			}
			value = next
		}
		t.Fatalf("requirement fails for: %v", value)
	}
}

// smallerList returns a shorter or smaller list that still fails, if there is one.
func smallerList(value []int, prop func([]int) bool) ([]int, bool) {
	candidates := [][]int{{}}
	if len(value) > 1 {
		candidates = append(candidates, value[:len(value)/2])
	}
	for index := range value {
		candidates = append(candidates, append(append([]int{}, value[:index]...), value[index+1:]...))
	}
	for index, number := range value {
		for _, smaller := range []int{0, number / 2} {
			if abs(smaller) < abs(number) {
				candidate := append([]int{}, value...)
				candidate[index] = smaller
				candidates = append(candidates, candidate)
			}
		}
	}
	for _, candidate := range candidates {
		if fmt.Sprint(candidate) != fmt.Sprint(value) && !prop(candidate) {
			return candidate, true
		}
	}
	return value, false
}
"""
