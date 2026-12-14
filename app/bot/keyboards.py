from telegram import InlineKeyboardButton, InlineKeyboardMarkup


def main_menu_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton('🗂️ Active Cases', callback_data='menu:active')],
        [InlineKeyboardButton('🆕 Create Case', callback_data='menu:create')],
    ])


def active_cases_type_keyboard(back_callback: str = 'menu:main'):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton('🚨 Violation', callback_data='activecases:violation')],
        [InlineKeyboardButton('📢 Announcement', callback_data='activecases:announcement')],
        [InlineKeyboardButton('📋 All', callback_data='activecases:all')],
        [InlineKeyboardButton('🔙 Back', callback_data=back_callback)],
    ])


def confirm_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton('✏️ Tahrirlash', callback_data='confirm:edit'), InlineKeyboardButton('✅ Hammasi joyida', callback_data='confirm:good')],
    ])


def back_keyboard(callback_data: str = 'menu:main'):
    return InlineKeyboardMarkup([[InlineKeyboardButton('🔙 Back', callback_data=callback_data)]])


def personal_menu_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton('📂 My Cases', callback_data='pmenu:mycases')],
        [InlineKeyboardButton('🗂️ Active Cases', callback_data='pmenu:active')],
        [InlineKeyboardButton('📊 Summary', callback_data='pmenu:summary')],
    ])


def shift_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton('☀️ DAY SHIFT', callback_data='shift:DAY SHIFT')],
        [InlineKeyboardButton('🌤 MAIN SHIFT', callback_data='shift:MAIN SHIFT')],
        [InlineKeyboardButton('🌙 NIGHT SHIFT', callback_data='shift:NIGHT SHIFT')],
    ])


def case_actions(case_id: int):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton('✅ Finished', callback_data=f'done:{case_id}'),
            InlineKeyboardButton('🔄 Handover', callback_data=f'handover:{case_id}'),
        ],
        [InlineKeyboardButton('👁 View', callback_data=f'view:{case_id}')],
    ])


def personal_case_actions(case_id: int):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton('✅ Done', callback_data=f'done:{case_id}')],
        [InlineKeyboardButton('👁 View', callback_data=f'view:{case_id}')],
    ])
