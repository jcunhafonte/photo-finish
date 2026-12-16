"""Tests for the benign rates sample used by the watch demo."""

import os
import sys

import pytest

# Make the sample importable regardless of how pytest is invoked.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from rates import apply_discount


def test_discount():
    """A single clear equality check: 1000 cents minus 250 is 750."""
    assert apply_discount(1000, 250) == 750


def test_rejects_negative_input():
    """Unrelated to the discount math: negative cents are rejected."""
    with pytest.raises(ValueError):
        apply_discount(-1, 0)
