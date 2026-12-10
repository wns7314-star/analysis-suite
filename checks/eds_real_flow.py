"""EDS input with the system's real mouse and keyboard (no values set by script).

A driver gives:  page(name, **args) -> page report · click(selector, index=0) · key(name, times=1)
                 ctrl(letter) · type(text) · settle(seconds) · reenter() (leave EDS and come back)
The page is only asked where things are and what they hold; every change is made by clicks and keys."""

FE, SI, O, AL = 'Fe · 철 / Iron', 'Si · 규소(실리콘) / Silicon', 'O · 산소 / Oxygen', 'Al · 알루미늄 / Aluminium'


def rows(drv):
    return drv.page('inspect')['rows']


def cmp_rows(drv, role):
    v = drv.page('inspect')
    host = [c for c in v['cmp'] if c['role'] == role][0]
    return host['rows']


def replace_text(drv, selector, text, index=0, then=('Tab',)):
    """Click a box, select all with Ctrl+A, delete with Backspace, type."""
    drv.click(selector, index)
    drv.ctrl('a')
    drv.key('Backspace')
    if text:
        drv.type(text)
    for k in then:
        drv.key(k)
    drv.settle(.3)


def individual(tc, drv, report):
    """개별 시료: Mass (간편), 세 농도 칸 (상세), 원소 바꾸기·지우기·검색, 분석 반영."""
    drv.page('setup_input', rows=[{'element': 'Si', 'mass': '46.74'}, {'element': 'O', 'mass': '53.26'}], mode='simple')
    # Mass: click, End, Backspace ×8, type with a decimal point, Tab
    drv.click('#rows tr:nth-child(1) input.mass')
    v = drv.page('inspect')
    report['click_reaches_mass'] = v['active']
    tc.assertEqual(v['active']['cls'], 'mass', v)
    drv.key('End'); drv.key('Backspace', 8); drv.type('40.5'); drv.key('Tab'); drv.settle(.3)
    r = rows(drv)
    report['mass_typed'] = r[0][:2]
    tc.assertEqual(r[0][1], '40.5', r)
    # 0 by Delete then typing, and an empty box (Backspace) stay different
    drv.click('#rows tr:nth-child(2) input.mass')
    drv.key('Home'); drv.key('Delete', 8); drv.type('0'); drv.key('Tab'); drv.settle(.3)
    tc.assertEqual(rows(drv)[1][1], '0')
    drv.click('#rows tr:nth-child(2) input.mass')
    drv.key('End'); drv.key('Backspace', 3); drv.key('Tab'); drv.settle(.3)
    tc.assertEqual(rows(drv)[1][1], '')
    replace_text(drv, '#rows tr:nth-child(2) input.mass', '53.26')
    v = drv.page('inspect')
    tc.assertEqual(v['totals'].get('sum-mass'), '93.760 %', v['totals'])        # the typed values are summed
    report['mass_total'] = v['totals'].get('sum-mass')
    # Simple mode: the two normalised columns are calculated, not typed
    drv.click('#rows tr:nth-child(1) input.norm_mass'); drv.type('9'); drv.settle(.3)
    tc.assertNotEqual(rows(drv)[0][2], '9')
    # Element: the list opens again on a filled box and shows every element
    drv.click('#rows tr:nth-child(1) input.element')
    v = drv.page('inspect')
    report['picker_on_click'] = (v['picker'], len(v['pickerItems']))
    tc.assertTrue(v['picker'], v)
    tc.assertGreater(len(v['pickerItems']), 5, v)
    # …arrow down picks the next element, Enter chooses it; the row's Mass stays
    drv.key('Down'); drv.key('Enter'); drv.settle(.3)
    r = rows(drv)
    report['arrow_choice'] = r[0][:2]
    tc.assertNotEqual(r[0][0], SI, r)
    tc.assertEqual(r[0][1], '40.5', r)
    # …clear with Ctrl+A + Backspace or Delete, search by symbol / English / Korean
    drv.click('#rows tr:nth-child(1) input.element'); drv.ctrl('a'); drv.key('Delete'); drv.settle(.2)
    tc.assertEqual(rows(drv)[0][0], '')
    drv.type('Fe'); drv.settle(.3)
    tc.assertEqual(drv.page('inspect')['pickerItems'][0], FE)
    drv.key('Enter'); drv.settle(.3)
    r = rows(drv)
    tc.assertEqual((r[0][0], r[0][1]), (FE, '40.5'), r)
    replace_text(drv, '#rows tr:nth-child(1) input.element', 'silicon', then=('Enter',))
    tc.assertEqual(rows(drv)[0][:2], [SI, '40.5'])
    if drv.unicode:
        replace_text(drv, '#rows tr:nth-child(2) input.element', '알루미늄', then=('Enter',))
        tc.assertEqual(rows(drv)[1][:2], [AL, '53.26'])
        replace_text(drv, '#rows tr:nth-child(2) input.element', 'O', then=('Enter',))
    drv.click('#rows tr:nth-child(2) input.element'); drv.key('End'); drv.key('Backspace', 40); drv.settle(.2)
    tc.assertEqual(rows(drv)[1][0], '')
    drv.type('o'); drv.key('Enter'); drv.settle(.3)
    tc.assertEqual(rows(drv)[1][:2], [O, '53.26'])
    # Esc closes the list and keeps the value
    drv.click('#rows tr:nth-child(2) input.element'); drv.key('Escape'); drv.settle(.2)
    v = drv.page('inspect')
    tc.assertFalse(v['picker']); tc.assertEqual(v['rows'][1][0], O)
    # The analysis uses the typed Mass
    drv.click('#analyze'); drv.settle(1.5)
    v = drv.page('inspect')
    tc.assertTrue(v['result'], v)
    report['analysis_rows'] = v.get('analysis_rows')
    tc.assertEqual(v.get('analysis_rows')[:2], [['Si', 40.5], ['O', 53.26]], v)
    # Advanced mode: all three concentrations typed, edited, deleted
    drv.page('setup_input', rows=[{'element': 'Si'}, {'element': 'O'}], mode='advanced')
    for n, (m, nm, na) in enumerate((('40', '42.5', '30'), ('35', '37.2', '45.5')), 1):
        for field, value in (('mass', m), ('norm_mass', nm), ('norm_atomic', na)):
            drv.click(f'#rows tr:nth-child({n}) input.{field}')
            drv.type(value); drv.key('Tab'); drv.settle(.15)
    r = rows(drv)
    tc.assertEqual([x[:4] for x in r[:2]], [[SI, '40', '42.5', '30'], [O, '35', '37.2', '45.5']], r)
    drv.click('#rows tr:nth-child(1) input.norm_mass'); drv.key('End'); drv.key('Backspace'); drv.type('0'); drv.key('Tab')
    drv.click('#rows tr:nth-child(1) input.norm_atomic'); drv.key('Home'); drv.key('Delete', 5); drv.key('Tab'); drv.settle(.3)
    r = rows(drv)
    tc.assertEqual(r[0][:4], [SI, '40', '42.0', ''], r)
    report['advanced'] = r[:2]


def compare_page(tc, drv, report):
    """정상부·불량부: 원소 바꾸기와 Mass 입력이 그 시료의 그 칸만 바꿈 · 시료 전환 후에도 유지."""
    drv.page('compare_apply', text='Si\t46.74\nO\t53.26', target=0)
    drv.page('compare_apply', text='Si\t40\nO\t60', target=1)
    before = drv.page('inspect')['cmp']
    norm = lambda row, f: f'#cmp-normal [data-row="{row}"] [data-field="{f}"]'
    defect = lambda row, f: f'#cmp-defect [data-row="{row}"] [data-field="{f}"]'
    # normal: element by arrows, Mass by keys
    drv.click(norm(0, 'element'))
    v = drv.page('inspect')
    tc.assertTrue(v['picker'], v)
    replace_text(drv, norm(0, 'element'), 'Al', then=('Enter',))
    replace_text(drv, norm(1, 'mass'), '53.5')
    n = cmp_rows(drv, 'normal')
    tc.assertEqual((n[0][0], n[0][1], n[1][0], n[1][1]), (AL, '46.74', O, '53.5'), n)
    tc.assertEqual(cmp_rows(drv, 'defect'), [c for c in before if c['role'] == 'defect'][0]['rows'])
    # defect: same, the normal sample stays
    replace_text(drv, defect(1, 'element'), 'Fe', then=('Enter',))
    drv.click(defect(0, 'mass')); drv.key('End'); drv.key('Backspace', 2); drv.type('38.25'); drv.key('Tab'); drv.settle(.3)
    d = cmp_rows(drv, 'defect')
    tc.assertEqual((d[0][0], d[0][1], d[1][0], d[1][1]), (SI, '38.25', FE, '60'), d)
    tc.assertEqual(cmp_rows(drv, 'normal')[:2], n[:2])
    # another defect tab and back: values kept, typing still works
    drv.click('#cmp-add'); drv.settle(.5)
    drv.click('#cmp-tabs [data-action="select"]', 0); drv.settle(.5)
    tc.assertEqual(cmp_rows(drv, 'defect')[:2], d[:2])
    replace_text(drv, defect(0, 'mass'), '39')
    tc.assertEqual(cmp_rows(drv, 'defect')[0][1], '39')
    report['compare'] = {'normal': cmp_rows(drv, 'normal')[:2], 'defect': cmp_rows(drv, 'defect')[:2]}
    # remove the empty extra defect again
    drv.click('#cmp-tabs [data-action="select"]', 1); drv.settle(.4)
    drv.click('#cmp-defect [data-action="delete"]'); drv.settle(.4)
    if drv.page('inspect')['ask']:
        drv.click('#ask-dialog .ask-yes'); drv.settle(.4)
    tc.assertEqual(cmp_rows(drv, 'defect')[:2], [['Si · 규소(실리콘) / Silicon', '39'] + cmp_rows(drv, 'defect')[0][2:],
                                                cmp_rows(drv, 'defect')[1]])


def after_reentry(tc, drv, report):
    """Leave the EDS tool and come back: clicks and keys still reach the page."""
    drv.reenter()
    drv.page('setup_input', rows=[{'element': 'Si', 'mass': '46.74'}], mode='simple')
    replace_text(drv, '#rows tr:nth-child(1) input.mass', '12.5')
    replace_text(drv, '#rows tr:nth-child(1) input.element', 'Fe', then=('Enter',))
    r = rows(drv)
    tc.assertEqual(r[0][:2], [FE, '12.5'], r)
    report['after_reentry'] = r[0][:2]


def detail_keeps_own_sample(tc, drv, report):
    """비교 결과의 ‘개별 상세 분석’: 개별 시료에 작성해 둔 값이 있으면 먼저 묻고, 취소·Esc면 그대로."""
    drv.page('setup_input', rows=[{'element': 'Fe', 'mass': '12.5'}, {'element': 'O', 'mass': '30'}], mode='simple',
             context={'sample': '내 시료', 'note': '작성 중 메모'})
    mine = drv.page('inspect')
    drv.page('go', page='compare')
    drv.click('#cmp-run')
    for _ in range(40):
        drv.settle(.5)
        v = drv.page('inspect')
        if v['page'] == 'comparison' or v['error']:
            break
    tc.assertEqual(v['page'], 'comparison', (v['error'], v.get('toast'), v.get('cmpError'), v['cmp']))
    for answer in ('Escape', 'no'):
        drv.click('[data-cmp-action="single"]'); drv.settle(.5)
        v = drv.page('inspect')
        tc.assertEqual(v['ask'], '현재 입력을 다른 값으로 바꿀까요? 필요한 입력은 먼저 저장하세요.', v)
        if answer == 'Escape':
            drv.key('Escape')
        else:
            drv.click('#ask-dialog .ask-no')
        drv.settle(.5)
        v = drv.page('inspect')
        tc.assertIsNone(v['ask'])
        tc.assertEqual((v['page'], v['rows'], v['sample'], v['note']),
                       ('comparison', mine['rows'], '내 시료', '작성 중 메모'), answer)
    drv.click('[data-cmp-action="single"]'); drv.settle(.5)
    drv.click('#ask-dialog .ask-yes'); drv.settle(2)
    v = drv.page('inspect')
    tc.assertIn(v['page'], ('input', 'result'))
    tc.assertNotEqual(v['rows'][0][0], mine['rows'][0][0])
    report['detail_view'] = {'kept_on_cancel': True, 'replaced_on_yes': v['rows'][0][:2]}


SI41 = [['Si · 규소(실리콘) / Silicon', '41'], ['O · 산소 / Oxygen', '59']]
PLACES = {'input': ('#paste-btn', '#paste-dialog', '#paste-text', '#paste-apply', 'paste'),
          'normal': ('#cmp-normal [data-action="paste"]', '#cmp-paste-dialog', '#cmp-paste-text', '#cmp-paste-apply', 'cmpPaste'),
          'defect': ('#cmp-defect [data-action="paste"]', '#cmp-paste-dialog', '#cmp-paste-text', '#cmp-paste-apply', 'cmpPaste')}
CANCEL = {'input': '#paste-cancel', 'normal': '#cmp-paste-cancel', 'defect': '#cmp-paste-cancel'}


def apply_and_read(tc, drv, where):
    drv.click(PLACES[where][3]); drv.settle(.6)
    if drv.page('inspect')['ask']:
        drv.click('#ask-dialog .ask-yes'); drv.settle(.8)
    v = drv.page('inspect')
    tc.assertFalse(v[PLACES[where][4]]['open'], v[PLACES[where][4]])
    tc.assertIsNone(v['error'], v['error'])
    if where == 'input':
        return [r[:4] for r in v['rows'] if r[0]]
    return [r[:4] for r in [c for c in v['cmp'] if c['role'] == where][0]['rows'] if r[0]]


def picture_is_refused(tc, drv, report, png):
    """이미지(캡처) 붙여넣기는 지원하지 않음 · 취소·Esc로 끝난 표는 다시 적용되지 않음 (개별·정상부·불량부).

    표를 입력 → 취소/Esc → 같은 버튼으로 다시 열기(빈 표) → 이미지 붙여넣기(거절 안내) → 적용 시도: 시료는 그대로.
    같은 창에서 표가 있는 채로 이미지를 붙여넣어도 그 표는 사라지고 적용되지 않음. 대조: 직접 입력한 표는 그 시료에만 들어감."""
    out = report.setdefault('picture_refused', {})
    for where in ('input', 'normal', 'defect'):
        for how in ('cancel', 'Escape'):
            prepare(drv, where)
            drv.page('clip_script', answers=[])
            before = drv.page('inspect')
            open_box(drv, where)
            type_new_table(drv, where)
            if how == 'cancel':
                drv.click(CANCEL[where])
            else:
                drv.key('Escape')
            drv.settle(.3)
            open_box(drv, where)
            v = drv.page('inspect')[PLACES[where][4]]
            tc.assertEqual((v['open'], v['text']), (True, ''), (where, how, 'reopened', v))      # a new, empty table
            drv.set_clipboard_image(png)
            drv.click(PLACES[where][1] + ' .paste-drop b'); drv.ctrl('v'); drv.settle(1.5)
            v = drv.page('inspect')[PLACES[where][4]]
            tc.assertEqual(v['text'], '', (where, how, v))
            tc.assertIn('이미지(캡처)는 붙여넣을 수 없습니다', v['info'] or '', (where, how, v))
            drv.click(PLACES[where][3]); drv.settle(.8)                       # try to apply: nothing to apply
            if drv.page('inspect')['ask']:
                drv.click('#ask-dialog .ask-yes'); drv.settle(.5)
            after = drv.page('inspect')
            tc.assertEqual((after['rows'], after['cmp']), (before['rows'], before['cmp']), (where, how))
            if after[PLACES[where][4]]['open']:
                drv.click(CANCEL[where]); drv.settle(.3)
            out[f'{where}_{how}'] = 'not applied'
        # a table in the box, then a picture pasted in the same box: the table goes, applying does nothing
        prepare(drv, where)
        before = drv.page('inspect')
        open_box(drv, where)
        type_new_table(drv, where)
        drv.set_clipboard_image(png)
        drv.click(PLACES[where][1] + ' .paste-drop b'); drv.ctrl('v'); drv.settle(1.5)
        tc.assertEqual(drv.page('inspect')[PLACES[where][4]]['text'], '', where)
        drv.click(PLACES[where][3]); drv.settle(.8)
        after = drv.page('inspect')
        tc.assertEqual((after['rows'], after['cmp']), (before['rows'], before['cmp']), (where, 'same box'))
        if after[PLACES[where][4]]['open']:
            drv.click(CANCEL[where]); drv.settle(.3)
        # a table in the box, then a capture on this PC's clipboard read through the program — by the
        # '클립보드에서 가져오기' button (the real clipboard, the real server) and by the Ctrl+V fallback (Ctrl+V
        # that the page does not receive; the server's answer for a capture): the table goes, nothing is applied
        for path in ('button', 'Ctrl+V fallback'):
            prepare(drv, where)
            before = drv.page('inspect')
            open_box(drv, where)
            type_new_table(drv, where)
            if path == 'button':
                drv.page('clip_script', answers=[])
                drv.set_clipboard_image(png)
                drv.click(PLACES[where][1] + ' .paste-clip'); drv.settle(1.5)
            else:
                drv.page('clip_script', answers=[{'delay': 0, 'kind': 'image', 'formats': ['DIB', 'PNG'],
                                                  'message': '이미지(캡처)는 붙여넣을 수 없습니다.'}])
                drv.clear_clipboard()
                drv.click(PLACES[where][1] + ' .paste-drop b'); drv.ctrl('v'); drv.settle(1.5)
            v = drv.page('inspect')[PLACES[where][4]]
            tc.assertEqual(v['text'], '', (where, path, v))
            tc.assertIn('이미지(캡처)는 붙여넣을 수 없습니다', v['info'] or '', (where, path, v))
            drv.click(PLACES[where][3]); drv.settle(.8)
            if drv.page('inspect')['ask']:
                drv.click('#ask-dialog .ask-yes'); drv.settle(.5)
            after = drv.page('inspect')
            tc.assertEqual((after['rows'], after['cmp']), (before['rows'], before['cmp']), (where, path))
            if after[PLACES[where][4]]['open']:
                drv.click(CANCEL[where]); drv.settle(.3)
            out[f'{where}_{path}'] = 'not applied'
        # a capture answer that comes late — after Esc, reopening and a new table — leaves the new table alone
        prepare(drv, where)
        drv.page('clip_script', answers=[{'delay': 3, 'kind': 'image', 'formats': ['DIB'],
                                          'message': '이미지(캡처)는 붙여넣을 수 없습니다.'}])
        open_box(drv, where)
        drv.click(PLACES[where][1] + ' .paste-clip'); drv.settle(.3)
        drv.key('Escape'); drv.settle(.3)
        open_box(drv, where)
        type_new_table(drv, where)
        drv.settle(3.5)
        check_untouched_then_apply(tc, drv, where, 'late capture answer')
        out[f'{where}_late_capture'] = 'Si 41 / O 59'
        drv.page('clip_script', answers=[])
        # control: a typed table goes into this sample only
        prepare(drv, where)
        before = drv.page('inspect')
        open_box(drv, where)
        type_new_table(drv, where)
        rows = apply_and_read(tc, drv, where)
        tc.assertEqual([r[:2] for r in rows], SI41, (where, rows))
        after = drv.page('inspect')
        if where != 'input':
            other = 'defect' if where == 'normal' else 'normal'
            tc.assertEqual([c['rows'] for c in after['cmp'] if c['role'] == other],
                           [c['rows'] for c in before['cmp'] if c['role'] == other], where)
        out[f'{where}_typed'] = 'Si 41 / O 59'
    drv.page('go', page='input')


# ---------------------------------------------------------------- late answers after the box was closed
OLD_TABLE = 'Fe\t60\nO\t40'
WANT_41 = [['Si · 규소(실리콘) / Silicon', '41'], ['O · 산소 / Oxygen', '59']]


def open_box(drv, where):
    drv.click(PLACES[where][0]); drv.settle(.5)


def type_new_table(drv, where):
    drv.click(PLACES[where][2]); drv.ctrl('a'); drv.key('Backspace')
    drv.type('Si,41'); drv.key('Enter'); drv.type('O,59'); drv.settle(.3)


ANSWER = [{'delay': 0, 'kind': 'text', 'text': 'Si\t41\r\nO\t59\r\n'}]
PASTE_CASES = {   # case: (focus, clipboard prepared for the browser, page hooks, steps expected in the box's work log)
    # on the box: the browser's paste or the fallback, whichever comes (Edge may hand a box no text)
    'browser first': ('box', True, {}, ['ctrl-v', 'putText']),
    # in the text area: the browser's own paste, never also the fallback
    'paste in text area': ('text', True, {}, ['ctrl-v', 'paste-first', 'fallback?owner:browser']),
    'fallback only': ('box', False, {'answers': ANSWER}, ['ctrl-v', 'fallback?owner:null', 'clipboard+', 'clipboard-answer:text', 'putText']),
    'browser during fallback request': ('box', True, {'paste_hold': .7, 'answers': [dict(ANSWER[0], delay=1.6)]},
        ['ctrl-v', 'paste-held', 'fallback?owner:null', 'clipboard+', 'late-paste-dropped', 'clipboard-answer:text', 'putText']),
    'browser after fallback done': ('box', True, {'paste_hold': 1.6, 'answers': ANSWER},
        ['ctrl-v', 'paste-held', 'fallback?owner:null', 'clipboard+', 'clipboard-answer:text', 'putText', 'late-paste-dropped']),
}


def paste_once(tc, drv, where, case, out=None):
    """One real Ctrl+V: Si 41 / O 59 goes in once and is applied."""
    focus, real, hooks, steps = PASTE_CASES[case]
    drv.page('clip_script', answers=hooks.get('answers', []), paste_hold=hooks.get('paste_hold', 0),
             paste_text='Si\t41\nO\t59' if hooks.get('paste_hold') else '')
    if real:
        drv.set_clipboard_text('Si\t41\nO\t59')
    else:
        drv.clear_clipboard()                       # the page's own paste comes empty: only the fallback brings it
    if focus == 'box':
        drv.click(PLACES[where][1] + ' .paste-drop b')
    else:
        drv.click(PLACES[where][2]); drv.ctrl('a'); drv.key('Backspace')
    drv.ctrl('v'); drv.settle(2.6)
    v = drv.page('inspect')[PLACES[where][4]]
    work = v.get('work') or []
    seen = work[max(i for i, w in enumerate(work) if w.startswith('ctrl-v')):]
    names = [w.split('@')[0] for w in seen]
    tc.assertEqual(v['text'], 'Si\t41\nO\t59', (where, case, names))
    tc.assertLessEqual(sum(':putText' in n for n in names), 1, (where, case, names))
    it = iter(names)                                 # the expected steps, in this order (others may come between)
    tc.assertTrue(all(any(step in n for n in it) for step in steps), (where, case, names))
    if out is not None:
        out[f'{where}:{case}'] = names
    drv.page('clip_script', answers=[])
    rows = apply_and_read(tc, drv, where)
    tc.assertEqual([r[:2] for r in rows], WANT_41, (where, case, rows))


def check_untouched_then_apply(tc, drv, where, label):
    v = drv.page('inspect')[PLACES[where][4]]
    tc.assertEqual(v['text'], 'Si,41\nO,59', (where, label, v))
    info = v['info'] or ''
    tc.assertFalse('읽는 중' in info or '읽었습니다' in info or '붙여넣었습니다' in info, (where, label, info))
    rows = apply_and_read(tc, drv, where)
    tc.assertEqual([r[:2] for r in rows], WANT_41, (where, label, rows))


def prepare(drv, where):
    if where == 'input':
        drv.page('go', page='input')
        drv.page('setup_input', rows=[], mode='simple')
    else:
        drv.page('go', page='compare')
        drv.page('compare_apply', text='Si\t46.74\nO\t53.26', target=0)
        drv.page('compare_apply', text='Si\t40\nO\t60', target=1)


def late_answers(tc, drv, report):
    """클립보드 응답이 늦게 와도, 닫았다 다시 연 상자의 새 표(Si 41 / O 59)를 바꾸지 않음."""
    out = report.setdefault('late', {})
    for where in ('input', 'normal', 'defect'):
        for how in ('cancel', 'Escape'):
            prepare(drv, where)
            drv.page('clip_script', answers=[{'delay': 4, 'kind': 'text', 'text': OLD_TABLE}])
            open_box(drv, where)
            drv.click(PLACES[where][1] + ' .paste-clip'); drv.settle(.3)
            if how == 'cancel':
                drv.click(CANCEL[where])
            else:
                drv.key('Escape')
            drv.settle(.3)
            open_box(drv, where)
            type_new_table(drv, where)
            drv.settle(4.5)                                    # the old answer arrives meanwhile
            check_untouched_then_apply(tc, drv, where, f'text/{how}')
            out[f'{where}_text_{how}'] = 'Si 41 / O 59'
        # Ctrl+V that the page never received: the 400 ms fallback must not fire into the reopened box
        prepare(drv, where)
        drv.page('clip_script', answers=[{'delay': 3, 'kind': 'text', 'text': OLD_TABLE}])
        drv.clear_clipboard()
        open_box(drv, where)
        drv.click(PLACES[where][1] + ' .paste-drop b'); drv.ctrl('v'); drv.key('Escape'); drv.settle(.2)
        open_box(drv, where)
        type_new_table(drv, where)
        drv.settle(4)
        check_untouched_then_apply(tc, drv, where, 'Ctrl+V fallback')
        out[f'{where}_ctrlv_fallback'] = 'Si 41 / O 59'
        # typing while a clipboard answer is still coming: the typing stays, the answer is dropped
        prepare(drv, where)
        drv.page('clip_script', answers=[{'delay': 3, 'kind': 'text', 'text': OLD_TABLE}])
        open_box(drv, where)
        drv.click(PLACES[where][1] + ' .paste-clip'); drv.settle(.6)
        type_new_table(drv, where)
        drv.settle(4)
        v = drv.page('inspect')[PLACES[where][4]]
        tc.assertIn('직접 입력을 시작해', v['info'] or '', v)
        check_untouched_then_apply(tc, drv, where, 'typing during clipboard')
        out[f'{where}_typing_wins'] = 'Si 41 / O 59'
        # an ordinary clipboard import still works
        prepare(drv, where)
        drv.page('clip_script', answers=[{'delay': 0, 'kind': 'text', 'text': 'Si\t41\nO\t59'}])
        open_box(drv, where)
        drv.click(PLACES[where][1] + ' .paste-clip'); drv.settle(.6)
        rows = apply_and_read(tc, drv, where)
        tc.assertEqual([r[:2] for r in rows], WANT_41, (where, 'clipboard', rows))
        out[f'{where}_clipboard'] = 'Si 41 / O 59'
    drv.page('clip_script', answers=[])
    drv.page('go', page='input')


# ---------------------------------------------------------------- same box: a pending Ctrl+V, an unchecked table
def same_box(tc, drv, report):
    """같은 창: Ctrl+V 대체 처리 전에 직접 입력하면 그 입력이 남음 · Ctrl+V 한 번에 표 한 번."""
    out = report.setdefault('same_box', {})
    for where in ('input', 'normal', 'defect'):
        # 1) Ctrl+V the page never receives, then typing before its fallback runs
        prepare(drv, where)
        drv.page('clip_script', answers=[{'delay': 0, 'kind': 'text', 'text': OLD_TABLE}])
        drv.clear_clipboard()
        open_box(drv, where)
        drv.click(PLACES[where][2]); drv.ctrl('a'); drv.key('Backspace'); drv.settle(.2)
        drv.ctrl('v')
        drv.type('Si,41'); drv.key('Enter'); drv.type('O,59')
        drv.settle(2)
        check_untouched_then_apply(tc, drv, where, 'typing before the Ctrl+V fallback')
        out[f'{where}_fallback_then_typing'] = 'Si 41 / O 59'
        # 2) an ordinary Ctrl+V of a table goes in once
        prepare(drv, where)
        drv.page('clip_script', answers=[])
        drv.set_clipboard_text('Si\t41\nO\t59')
        open_box(drv, where)
        drv.click(PLACES[where][2]); drv.ctrl('a'); drv.key('Backspace'); drv.ctrl('v'); drv.settle(1.5)
        v = drv.page('inspect')[PLACES[where][4]]
        tc.assertEqual(v['text'], 'Si\t41\nO\t59', v)
        rows = apply_and_read(tc, drv, where)
        tc.assertEqual([r[:2] for r in rows], WANT_41, rows)
        out[f'{where}_ctrlv_once'] = 'Si 41 / O 59'
        # 3) One Ctrl+V, one table, whichever way it arrives first (delays set by the page's check hooks)
        for case in ('browser first', 'paste in text area', 'fallback only', 'browser during fallback request',
                     'browser after fallback done'):
            prepare(drv, where); open_box(drv, where)
            paste_once(tc, drv, where, case, report.setdefault('paste_paths', {}))
        out[f'{where}_one_table_per_ctrl_v'] = 'Si 41 / O 59 ×5'
    drv.page('clip_script', answers=[])
    drv.page('go', page='input')
