"""Benign sample module for the photo-finish watch demo.

Released under the MIT License as part of this repository; see the
repository's LICENSE file for the full text.

Pure integer arithmetic on cents: no network, no credentials, no
side effects.
"""


def apply_discount(price_cents, discount_cents):
    """Return the price in cents after applying a discount.

    Both arguments are non-negative integers representing cents.
    The result is clamped at zero so a discount never makes the
    price negative.
    """
    if not isinstance(price_cents, int) or not isinstance(discount_cents, int):
        raise TypeError("price_cents and discount_cents must be ints")
    if price_cents < 0 or discount_cents < 0:
        raise ValueError("price_cents and discount_cents must be non-negative")
    return max(price_cents - discount_cents, 0)
