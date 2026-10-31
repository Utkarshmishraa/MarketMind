from discount import apply_discount


def order_total(items, discount_pct=0):
    """Total of price * quantity over (price, quantity) pairs, minus a percentage discount.

    A discount_pct of 20 means 20 percent off.
    """
    subtotal = sum(price * qty for price, qty in items)
    return round(apply_discount(subtotal, discount_pct), 2)
