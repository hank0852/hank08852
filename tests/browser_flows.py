"""Run with Python Playwright and Chromium from the project root."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from shutil import which
from threading import Thread

from playwright.sync_api import expect, sync_playwright


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def add_game(page, name):
    page.locator('#game-name').fill(name)
    page.locator('#add-game-form button').click()
    expect(page.locator('.game-card h2', has_text=name)).to_be_visible()


def check_genres(page, url):
    page.goto(url + '/games.html')
    add_game(page, '原神')
    page.locator('.genre-manager summary').click()
    page.locator('#theme-name').fill('レイド')
    page.locator('#genre-art').select_option('mmorpg')
    page.locator('#theme-name').press('Enter')
    expect(page.get_by_role('radio', name='レイド', exact=True)).to_be_checked()
    add_game(page, '星の旅')
    page.locator('#edit-theme').select_option(label='レイド')
    page.locator('#theme-name').fill('共同探索')
    page.locator('#genre-art').select_option('strategy')
    page.locator('#theme-name').press('Enter')
    card = page.locator('.game-card').filter(has_text='星の旅')
    expect(card.locator('.game-name p')).to_have_text('共同探索')
    page.reload()
    expect(card.locator('.game-cover img')).to_have_attribute('src', 'assets/strategy.webp')
    expect(page.get_by_role('radio')).to_have_count(5)
    expect(page.get_by_role('radio', name='レイド', exact=True)).to_have_count(0)


def check_writes(context, url):
    # Focus and storage events cross actual tabs in the same browser origin.
    pages = [context.new_page(), context.new_page()]
    for page in pages:
        page.goto(url + '/tasks.html')
    for iteration in range(20):
        title = f'同時追加-{iteration}'
        for index, page in enumerate(pages):
            page.locator('.custom-task-form input').nth(index).fill(title)
        deadline = pages[0].evaluate('Date.now() + 180')
        for index, page in enumerate(pages):
            page.evaluate('''([index, deadline]) => {
                setTimeout(() => document.querySelectorAll('.custom-task-form')[index].requestSubmit(),
                    Math.max(0, deadline - Date.now()));
            }''', [index, deadline])
        for page in pages:
            expect(page.get_by_text(title, exact=True)).to_have_count(2)
    pages[0].reload()
    for group in pages[0].locator('.task-panel').all():
        expect(group.get_by_role('checkbox')).to_have_count(22)
    return pages


def check_controls(page, tasks, url):
    card_link = page.locator('.game-actions a').first
    card_link.focus()
    check = tasks.locator('.task-panel').first.get_by_role('checkbox', name='ログイン', exact=False)
    check.check()
    expect(page.locator('.game-cover .badge').first).to_have_text('ログイン済み')
    expect(card_link).to_be_focused()
    tasks.reload()
    expect(check).to_be_checked()

    task_input = tasks.locator('.custom-task-form input').last
    task_input.fill('ログイン')
    task_input.press('Enter')
    error = tasks.locator('.field-error')
    expect(error).to_have_text('同じ名前のタスクは登録済みです。')
    expect(error).to_be_in_viewport()
    expect(task_input).to_have_attribute('aria-describedby', error.get_attribute('id'))
    task_input.fill('週末の探索')
    task_input.press('Enter')
    expect(error).to_have_count(0)

    page.goto(url + '/index.html')
    expect(page.locator('#hero-title')).to_have_text('今日のチェックリスト')
    expect(page.locator('#logged-count')).to_have_text('1')
    expect(page.locator('#dashboard-tasks input').first).to_be_in_viewport()
    check.uncheck()
    expect(page.locator('#logged-count')).to_have_text('0')


def check_upgrade(browser, url):
    context = browser.new_context()
    page = context.new_page()
    page.goto(url + '/games.html')
    # Seed a real v2 browser record, including a renamed default and a checked task.
    page.evaluate("""() => {
        const key = GameDailyStore.STORAGE_KEY;
        const day = GameDailyStore.localDate(new Date());
        localStorage.setItem(key, JSON.stringify({
            version: 2,
            themes: [
                {id:'genshin', name:'森'}, {id:'starrail', name:'レイド'},
                {id:'zzz', name:'街'}, {id:'wuwa', name:'海'}
            ],
            games: [{id:'old-game', name:'旧ゲーム', theme:'starrail', tasks:[
                {id:'daily', title:'デイリーミッション', kind:'daily', completedOn:null},
                {id:'login', title:'ログイン', kind:'login', completedOn:day}
            ]}]
        }));
    }""")
    page.reload()
    expect(page.get_by_role('radio', name='スマホゲーム')).to_have_count(1)
    expect(page.locator('.game-card .game-name p')).to_have_text('レイド')
    page.goto(url + '/tasks.html')
    login = page.get_by_role('checkbox', name='ログイン', exact=False)
    expect(login).to_be_checked()
    login.uncheck()
    expect(page.locator('#app-message')).to_have_text('未完了に戻しました。')
    page.reload()
    expect(login).not_to_be_checked()
    page.goto(url + '/games.html')
    expect(page.locator('.game-card h2')).to_have_text('旧ゲーム')
    expect(page.locator('.game-card .game-name p')).to_have_text('レイド')
    context.close()


def main():
    handler = partial(QuietHandler, directory=Path(__file__).resolve().parents[1])
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        url = f'http://127.0.0.1:{server.server_port}'
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or which('chromium'))
        check_upgrade(browser, url)
        print('Legacy browser migration passed')
        for fallback in (False, True):
            ctx = browser.new_context(viewport={'width': 390, 'height': 844})
            if fallback:
                ctx.add_init_script("delete window.BroadcastChannel")
            page = ctx.new_page()
            errors = []
            ctx.on('weberror', lambda error: errors.append(str(error.error)))
            page.goto(url + '/tasks.html')
            expect(page.locator('.empty-state h3')).to_have_text('タスクはまだありません')
            check_genres(page, url)
            tasks, _ = check_writes(ctx, url)
            check_controls(page, tasks, url)
            assert not errors, errors
            print('40/40 writes, genre editing, validation, focus and checkmarks passed:',
                  'storage-event refresh' if fallback else 'BroadcastChannel refresh')
            ctx.close()
        browser.close()
        server.shutdown()


if __name__ == '__main__':
    main()
