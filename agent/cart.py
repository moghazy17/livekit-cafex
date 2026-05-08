"""Per-session cart state for multi-item drink orders."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field


CART_MAX_TOTAL_QUANTITY = 10
ADD_QUANTITY_PER_CALL_MAX = 5


class CartItemNotPresentError(ValueError):
    """Raised when removing an item that is not in the cart."""


class CartQuantityError(ValueError):
    """Raised when a cart operation receives an invalid quantity."""


class CartCapError(ValueError):
    """Raised when an add would exceed the cart-wide item cap."""


@dataclass
class Cart:
    _items: OrderedDict[str, int] = field(default_factory=OrderedDict)

    def add(self, name: str, quantity: int) -> None:
        if quantity < 1 or quantity > ADD_QUANTITY_PER_CALL_MAX:
            raise CartQuantityError("quantity must be 1-5")
        if self.total_quantity() + quantity > CART_MAX_TOTAL_QUANTITY:
            raise CartCapError("cart cap reached")

        if name in self._items:
            self._items[name] += quantity
        else:
            self._items[name] = quantity

    def remove(self, name: str, quantity: int | None = None) -> None:
        if name not in self._items:
            raise CartItemNotPresentError(name)

        if quantity is None:
            del self._items[name]
            return

        if quantity < 1:
            raise CartQuantityError("quantity must be positive")

        current = self._items[name]
        if quantity > current:
            raise CartQuantityError("quantity exceeds cart entry")

        remaining = current - quantity
        if remaining == 0:
            del self._items[name]
        else:
            self._items[name] = remaining

    def total_quantity(self) -> int:
        return sum(self._items.values())

    def is_empty(self) -> bool:
        return not self._items

    def to_payload_items(self) -> list[tuple[str, int]]:
        return list(self._items.items())

    def to_json(self) -> dict[str, object]:
        return {
            "items": [{"name": name, "quantity": quantity} for name, quantity in self._items.items()],
            "total_quantity": self.total_quantity(),
        }
