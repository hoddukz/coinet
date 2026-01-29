# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/strategies/__init__.py

"""Strategy modules for coinet."""

from .long_track import LongTrackStrategy
from .multi_position_helper import (
    get_multi_position_context,
    can_open_new_position,
    calculate_buy_amount_from_decision,
    record_position_opened,
    set_position_closing,
    rollback_position_closing,
    close_position,
    get_positions_for_exit_check,
    get_position_by_symbol,
    print_multi_position_status,
    migrate_single_to_multi,
)

__all__ = [
    'LongTrackStrategy',
    # P1-610: Multi-position helpers
    'get_multi_position_context',
    'can_open_new_position',
    'calculate_buy_amount_from_decision',
    'record_position_opened',
    'set_position_closing',
    'rollback_position_closing',
    'close_position',
    'get_positions_for_exit_check',
    'get_position_by_symbol',
    'print_multi_position_status',
    'migrate_single_to_multi',
]
