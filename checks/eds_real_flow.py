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


ESPRIT_TEXT = 'Element\tMass\tNorm. mass\tNorm. atomic\nSi\t40\t42.5\t30\nO\t35\t37.2\t45.5\nC\t19.1\t20.3\t24.5'
ESPRIT_ROWS = [['Si · 규소(실리콘) / Silicon', '40', '42.5', '30'], ['O · 산소 / Oxygen', '35', '37.2', '45.5'],
               ['C · 탄소 / Carbon', '19.1', '20.3', '24.5']]


def wait_capture(drv, which='paste', seconds=200):
    for _ in range(int(seconds / .5)):
        drv.settle(.5)
        v = drv.page('inspect')[which]
        if v['state'] or (v['info'] and ('읽지 못' in v['info'] or '찾지 못' in v['info'])):
            return v
    raise AssertionError('capture was not read')


def captures(tc, drv, report, pdf_png, plain_png, cut_png):
    """PDF 캡처: Ctrl+V · ‘클립보드에서 가져오기’ · ‘이미지 파일 열기’ — 원소별 세 농도값 대조, 취소·Esc 무변경."""
    def mine():
        drv.page('setup_input', rows=[{'element': 'Fe', 'mass': '12.5'}], mode='simple', context={'sample': '내 시료', 'note': '메모'})
        drv.page('go', page='input')
        return drv.page('inspect')
    # 1) Ctrl+V of a PDF screen capture; Esc leaves everything as it was
    before = mine()
    drv.click('#paste-btn'); drv.settle(.4)
    drv.set_clipboard_image(pdf_png)
    drv.click('#paste-dialog .capture-drop b'); drv.ctrl('v')
    v = wait_capture(drv)
    tc.assertEqual(v['text'], ESPRIT_TEXT, v)
    tc.assertFalse(v['applyDisabled'])
    tc.assertEqual([c['role'] for c in v['state']['columns']],
                   ['skip', 'skip', 'mass', 'norm_mass', 'norm_atomic', 'skip', 'skip'])
    report['ctrl_v_pdf'] = v['text']
    # which way the picture came: the page's paste event, or the Ctrl+V fallback reading the clipboard (no click
    # on the box's own 'clipboard' button: that would show as clipboard work without a Ctrl+V before it)
    work = v.get('work') or []
    report['ctrl_v_pdf_path'] = [w.split('@')[0] for w in work if w.split('@')[0].split(':')[0] in ('ctrl-v', 'paste') or 'clipboard' in w or 'fallback' in w]
    tc.assertTrue(any(w.startswith('ctrl-v') for w in work), work)
    drv.key('Escape'); drv.settle(.4)
    after = drv.page('inspect')
    tc.assertFalse(after['paste']['open'])
    tc.assertEqual((after['rows'], after['sample'], after['note'], after['mode']),
                   (before['rows'], before['sample'], before['note'], before['mode']))
    # 2) ‘클립보드에서 가져오기’ of a plain PNG capture; 취소 leaves everything; then apply (asks first)
    drv.click('#paste-btn'); drv.settle(.4)
    drv.set_clipboard_image(plain_png)
    drv.click('#paste-dialog .capture-clip')
    v = wait_capture(drv)
    tc.assertEqual(v['text'], ESPRIT_TEXT, v)
    drv.click('#paste-cancel'); drv.settle(.4)
    after = drv.page('inspect')
    tc.assertEqual((after['rows'], after['sample']), (before['rows'], before['sample']))
    drv.click('#paste-btn'); drv.settle(.4)
    drv.click('#paste-dialog .capture-clip')
    wait_capture(drv)
    drv.click('#paste-apply'); drv.settle(.5)
    tc.assertTrue(drv.page('inspect')['ask'])
    drv.click('#ask-dialog .ask-yes'); drv.settle(.8)
    after = drv.page('inspect')
    tc.assertEqual([r[:4] for r in after['rows'][:3]], ESPRIT_ROWS, after['rows'])
    tc.assertEqual(after['mode'], 'advanced')
    report['clipboard_button'] = after['rows'][:3]
    # 3) ‘이미지 파일 열기’: the Windows file box, typed path, Enter
    mine()
    drv.click('#paste-btn'); drv.settle(.4)
    drv.click('#paste-dialog .capture-open'); drv.settle(2.5)
    drv.type(str(pdf_png)); drv.key('Enter')
    v = wait_capture(drv)
    tc.assertEqual(v['text'], ESPRIT_TEXT, v)
    drv.click('#paste-apply'); drv.settle(.5)
    drv.click('#ask-dialog .ask-yes'); drv.settle(.8)
    tc.assertEqual([r[:4] for r in drv.page('inspect')['rows'][:3]], ESPRIT_ROWS)
    report['file_open'] = 'ok'
    # 4) header cut off: no numbers go in by order; applying waits until the columns are named
    mine()
    drv.click('#paste-btn'); drv.settle(.4)
    drv.set_clipboard_image(cut_png)
    drv.click('#paste-dialog .capture-drop b'); drv.ctrl('v')
    v = wait_capture(drv)
    tc.assertEqual(v['text'], '', v)
    tc.assertTrue(v['applyDisabled'], v)
    tc.assertTrue(all(c['role'] in (None, 'skip') for c in v['state']['columns']), v)
    report['header_cut'] = {'text': v['text'], 'apply_disabled': v['applyDisabled']}
    drv.key('Escape'); drv.settle(.4)
    tc.assertEqual(drv.page('inspect')['rows'][0][:2], ['Fe · 철 / Iron', '12.5'])
    # 5) compare page: the capture goes to the chosen defect only
    drv.page('compare_apply', text='Si\t46.74\nO\t53.26', target=0)
    drv.page('compare_apply', text='Si\t40\nO\t60', target=1)
    before = drv.page('inspect')['cmp']
    drv.click('#cmp-defect [data-action="paste"]'); drv.settle(.4)
    drv.set_clipboard_image(pdf_png)
    drv.click('#cmp-paste-dialog .capture-drop b'); drv.ctrl('v')
    v = wait_capture(drv, 'cmpPaste')
    tc.assertEqual(v['text'], ESPRIT_TEXT, v)
    drv.key('Escape'); drv.settle(.4)
    tc.assertEqual(drv.page('inspect')['cmp'], before)
    drv.click('#cmp-defect [data-action="paste"]'); drv.settle(.4)
    drv.click('#cmp-paste-dialog .capture-clip')
    wait_capture(drv, 'cmpPaste')
    drv.click('#cmp-paste-apply'); drv.settle(.5)
    if drv.page('inspect')['ask']:
        drv.click('#ask-dialog .ask-yes'); drv.settle(.6)
    after = drv.page('inspect')['cmp']
    normal = [c for c in after if c['role'] == 'normal'][0]
    defect = [c for c in after if c['role'] == 'defect'][0]
    tc.assertEqual(normal, [c for c in before if c['role'] == 'normal'][0])
    tc.assertEqual([r[:4] for r in defect['rows'][:3]], ESPRIT_ROWS, defect)
    report['compare_capture'] = defect['rows'][:3]


# ---------------------------------------------------------------- partly read columns, checks, own corrections
SIOFETE = ['Si · 규소(실리콘) / Silicon', 'O · 산소 / Oxygen', 'Fe · 철 / Iron', 'Te · 텔루륨 / Tellurium']
PLACES = {'input': ('#paste-btn', '#paste-dialog', '#paste-text', '#paste-apply', 'paste'),
          'normal': ('#cmp-normal [data-action="paste"]', '#cmp-paste-dialog', '#cmp-paste-text', '#cmp-paste-apply', 'cmpPaste'),
          'defect': ('#cmp-defect [data-action="paste"]', '#cmp-paste-dialog', '#cmp-paste-text', '#cmp-paste-apply', 'cmpPaste')}


def read_capture(drv, where, image):
    opener, dialog, _, _, key = PLACES[where]
    drv.click(opener); drv.settle(.5)
    drv.set_clipboard_image(image)
    drv.click(dialog + ' .capture-drop b'); drv.ctrl('v')
    return wait_capture(drv, key)


def state(drv, where):
    return drv.page('inspect')[PLACES[where][4]]


def edit_cell(drv, where, line, column, value, old):
    """Change one cell of the preview box with the keyboard: line 1 = first element (line 0 is the header)."""
    text = PLACES[where][2]
    drv.click(text)
    drv.ctrl('Home')
    if line:
        drv.key('Down', line)
    drv.key('Home')
    cells = old.split('\n')[line].split('\t')
    drv.key('Right', sum(len(c) + 1 for c in cells[:column]) + len(cells[column]))
    if cells[column]:
        drv.key('Backspace', len(cells[column]))
    if value:
        drv.type(value)
    drv.settle(.3)


def choose(drv, where, col, option):
    """Pick ‘넣지 않음’ (0) / Mass (1) / Norm. mass (2) / Norm. atomic (3) in a column's box with mouse and keys."""
    drv.click(f'{PLACES[where][1]} select[data-col="{col}"]'); drv.settle(.3)
    drv.key('Home')
    if option:
        drv.key('Down', option)
    drv.key('Enter'); drv.settle(.4)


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


def partial_columns(tc, drv, report, img):
    """인식 → 미리보기 → 빈 값 채우기 또는 열 제외 → 확인 → 표 적용 (개별·정상부·불량부)."""
    out = report.setdefault('partial', {})
    import os
    if os.environ.get('EDS_FLOW_ONLY') == 'D':     # diagnosis on older code: run only part D
        return conflict_part(tc, drv, out, img)
    # A. every Atom read: applies as is
    drv.page('setup_input', rows=[{'element': 'Fe', 'mass': '12.5'}], mode='simple')
    v = read_capture(drv, 'input', img['full'])
    tc.assertFalse(v['applyDisabled'], v)
    rows = apply_and_read(tc, drv, 'input')
    tc.assertEqual(rows, [[e, m, m, a] for e, m, a in zip(SIOFETE, ('14', '8', '26', '52'), ('21', '21', '20', '17'))], rows)
    out['atom_complete'] = rows
    # B. Atom read only for Si (the reported table): blank O·Fe·Te are named, apply is held
    drv.page('setup_input', rows=[{'element': 'Fe', 'mass': '12.5'}], mode='simple')
    v = read_capture(drv, 'input', img['first_only'])
    tc.assertTrue(v['applyDisabled'], v)
    tc.assertIn('Norm. atomic: O, Fe, Te', v['state']['why'], v)
    out['first_only_held'] = v['state']['why']
    #    B1. fill the three blanks by hand from the picture → apply
    text = v['text']
    for line, value in ((2, '21'), (3, '20'), (4, '17')):
        edit_cell(drv, 'input', line, 3, value, text)
        text = state(drv, 'input')['text']
    v = state(drv, 'input')
    tc.assertFalse(v['applyDisabled'], v)
    rows = apply_and_read(tc, drv, 'input')
    tc.assertEqual([r[3] for r in rows], ['14', '21', '20', '17'], rows)
    out['first_only_filled'] = rows
    #    B2. or leave the Atom column out: the checked Mass·Norm. mass go in
    drv.page('setup_input', rows=[{'element': 'Fe', 'mass': '12.5'}], mode='simple')
    v = read_capture(drv, 'input', img['first_only'])
    atom = [i for i, c in enumerate(v['state']['columns']) if c['role'] == 'norm_atomic'][0]
    choose(drv, 'input', atom, 0)
    v = state(drv, 'input')
    tc.assertTrue(v['applyDisabled'], v)                              # a changed mapping is checked again
    tc.assertIn('확인', v['state']['why'])
    drv.click('#paste-dialog .map-confirm'); drv.settle(.3)
    v = state(drv, 'input')
    tc.assertFalse(v['applyDisabled'], v)
    rows = apply_and_read(tc, drv, 'input')
    tc.assertEqual(rows, [[e, m, m, ''] for e, m in zip(SIOFETE, ('14', '8', '26', '52'))], rows)
    out['atom_left_out'] = rows
    # C. only the last row's Atom missing: Te is named; filled → applied
    drv.page('setup_input', rows=[{'element': 'Fe', 'mass': '12.5'}], mode='simple')
    v = read_capture(drv, 'input', img['last_blank'])
    tc.assertTrue(v['applyDisabled'], v)
    tc.assertIn('Norm. atomic: Te', v['state']['why'], v)
    edit_cell(drv, 'input', 4, 3, '17', v['text'])
    rows = apply_and_read(tc, drv, 'input')
    tc.assertEqual([r[3] for r in rows], ['21', '21', '20', '17'], rows)
    out['last_row_filled'] = rows
    conflict_part(tc, drv, out, img)
    compare_part(tc, drv, out, img)


def conflict_part(tc, drv, out, img):
    # D. header/number conflict (no At. No. column): own correction 52→53 survives ‘확인’ and a remap;
    #    leaving Atom out does not count as checking Mass·Norm. mass
    drv.page('setup_input', rows=[{'element': 'Fe', 'mass': '12.5'}], mode='simple')
    v = read_capture(drv, 'input', img['conflict'])
    tc.assertTrue(v['applyDisabled'], v)
    if any('check' in c for c in v['state']['columns']):
        tc.assertEqual([c['check'] for c in v['state']['columns']], [True, True, False], v)
    edit_cell(drv, 'input', 4, 1, '53', v['text'])
    tc.assertIn('Te\t53\t52\t17', state(drv, 'input')['text'])
    drv.click('#paste-dialog .map-confirm'); drv.settle(.3)
    v = state(drv, 'input')
    tc.assertIn('Te\t53\t52\t17', v['text'], v)                      # ‘확인’ keeps the box as it is
    choose(drv, 'input', 2, 0)                                         # Atom → 넣지 않음
    v = state(drv, 'input')
    tc.assertIn('Te\t53\t52\t', v['text'], v)                          # the other column's correction stays
    tc.assertTrue(v['applyDisabled'], v)                               # and Mass·Norm. mass still need the check
    drv.click('#paste-dialog .map-confirm'); drv.settle(.3)
    rows = apply_and_read(tc, drv, 'input')
    tc.assertEqual(rows[3], [SIOFETE[3], '53', '52', ''], rows)
    out['own_value_kept'] = rows[3]


def compare_part(tc, drv, out, img):
    # E. normal: leave Atom out · defect: fill the blanks — each sample gets only its own numbers
    drv.page('go', page='compare')
    drv.page('compare_apply', text='Si\t46.74\nO\t53.26', target=0)
    drv.page('compare_apply', text='Si\t40\nO\t60', target=1)
    v = read_capture(drv, 'normal', img['first_only'])
    atom = [i for i, c in enumerate(v['state']['columns']) if c['role'] == 'norm_atomic'][0]
    choose(drv, 'normal', atom, 0)
    drv.click('#cmp-paste-dialog .map-confirm'); drv.settle(.3)
    normal = apply_and_read(tc, drv, 'normal')
    tc.assertEqual([r[:3] for r in normal], [[e, m, m] for e, m in zip(SIOFETE, ('14', '8', '26', '52'))], normal)
    defect_before = [c for c in drv.page('inspect')['cmp'] if c['role'] == 'defect'][0]['rows']
    tc.assertEqual([r[:2] for r in defect_before if r[0]][:2], [['Si · 규소(실리콘) / Silicon', '40'], ['O · 산소 / Oxygen', '60']])
    v = read_capture(drv, 'defect', img['first_only'])
    text = v['text']
    for line, value in ((2, '21'), (3, '20'), (4, '17')):
        edit_cell(drv, 'defect', line, 3, value, text)
        text = state(drv, 'defect')['text']
    defect = apply_and_read(tc, drv, 'defect')
    tc.assertEqual([r[3] for r in defect], ['14', '21', '20', '17'], defect)
    tc.assertEqual([r[:3] for r in [c for c in drv.page('inspect')['cmp'] if c['role'] == 'normal'][0]['rows'] if r[0]],
                   [r[:3] for r in normal])
    out['compare'] = {'normal': normal, 'defect': defect}
    drv.page('go', page='input')


# ---------------------------------------------------------------- moved / added / renamed preview rows
SWAP_WANT = {'O': ('8', '8', '34'), 'Si': ('14', '14', '27'), 'Fe': ('26', '26', '31'), 'Te': ('52', '52', '8')}


def move_line_down(drv, where, line):
    """Cut preview line `line` (1 = first element) and put it one line lower: Shift+Down, Ctrl+X, Down, Ctrl+V."""
    drv.click(PLACES[where][2])
    drv.ctrl('Home')
    drv.key('Down', line); drv.key('Home')
    drv.shift('Down'); drv.ctrl('x'); drv.settle(.2)
    drv.key('Down'); drv.key('Home'); drv.ctrl('v'); drv.settle(.4)


def columns_of(v):
    cols = v['state']['columns']
    atom = [i for i, c in enumerate(cols) if c['role'] == 'norm_atomic'][0]
    extra = [i for i, c in enumerate(cols) if c['role'] is None][0]
    return atom, extra


def symbols(rows):
    return [r[0].split(' ')[0] for r in rows]


def swapped_rows(tc, drv, report, img):
    """Si·O 행을 바꾼 뒤 Atom → 넣지 않음, 별도 열 → Norm. atomic: 값은 원소를 따라감 (개별·정상부·불량부)."""
    out = report.setdefault('swapped', {})
    for where in ('input', 'normal', 'defect'):
        if where == 'input':
            drv.page('go', page='input')
            drv.page('setup_input', rows=[{'element': 'Fe', 'mass': '12.5'}], mode='simple')
        else:
            drv.page('go', page='compare')
            drv.page('compare_apply', text='Si\t46.74\nO\t53.26', target=0)
            drv.page('compare_apply', text='Si\t40\nO\t60', target=1)
        v = read_capture(drv, where, img)
        tc.assertEqual(v['text'].split('\n')[1:], ['Si\t14\t14\t25', 'O\t8\t8\t25', 'Fe\t26\t26\t25', 'Te\t52\t52\t25'], v)
        move_line_down(drv, where, 1)                              # Si below O
        v = state(drv, where)
        tc.assertEqual(v['text'].split('\n')[1:3], ['O\t8\t8\t25', 'Si\t14\t14\t25'], v)
        atom, extra = columns_of(v)
        choose(drv, where, atom, 0)
        choose(drv, where, extra, 3)
        v = state(drv, where)
        tc.assertEqual(v['text'].split('\n')[1:], ['O\t8\t8\t34', 'Si\t14\t14\t27', 'Fe\t26\t26\t31', 'Te\t52\t52\t8'], v)
        tc.assertTrue(v['applyDisabled'])                         # changed mapping: checked again first
        drv.click(PLACES[where][1] + ' .map-confirm'); drv.settle(.3)
        rows = apply_and_read(tc, drv, where)
        tc.assertEqual(symbols(rows), ['O', 'Si', 'Fe', 'Te'], rows)
        tc.assertEqual({r[0].split(' ')[0]: tuple(r[1:4]) for r in rows}, SWAP_WANT, rows)
        out[where] = rows
    drv.page('go', page='input')


def unclear_rows(tc, drv, report, img):
    """원소명 변경·행 삭제·중복 행 추가·취소: 연결이 불확실한 값은 추정하지 않고 적용을 막음."""
    out = report.setdefault('unclear', {})
    def fresh():
        drv.page('setup_input', rows=[{'element': 'Fe', 'mass': '12.5'}], mode='simple', context={'sample': '내 시료'})
        return read_capture(drv, 'input', img)
    # renamed element: no value is guessed for it, applying waits; typed value then goes in
    v = fresh()
    edit_cell(drv, 'input', 1, 0, 'Al', v['text'])
    atom, extra = columns_of(v)
    choose(drv, 'input', atom, 0)
    asked = drv.page('inspect')['ask'] or ''
    tc.assertIn('Al Norm. atomic 25(캡처 원본 행과 연결 안 됨)', asked)          # nothing unlinked goes silently
    drv.click('#ask-dialog .ask-yes'); drv.settle(.4)
    choose(drv, 'input', extra, 3)
    v = state(drv, 'input')
    tc.assertEqual(v['text'].split('\n')[1:], ['Al\t14\t14\t', 'O\t8\t8\t34', 'Fe\t26\t26\t31', 'Te\t52\t52\t8'], v)
    drv.click('#paste-dialog .map-confirm'); drv.settle(.3)
    v = state(drv, 'input')
    tc.assertTrue(v['applyDisabled'], v)
    tc.assertIn('Al Norm. atomic', v['state']['why'], v)
    edit_cell(drv, 'input', 1, 3, '27', v['text'])
    v = state(drv, 'input')
    tc.assertFalse(v['applyDisabled'], v)
    rows = apply_and_read(tc, drv, 'input')
    tc.assertEqual([r[:4] for r in rows][0][1:], ['14', '14', '27'])
    tc.assertEqual(symbols(rows), ['Al', 'O', 'Fe', 'Te'])
    out['renamed'] = rows
    # deleted line: the others keep their own values
    v = fresh()
    drv.click('#paste-text'); drv.ctrl('Home'); drv.key('Down', 3); drv.key('Home'); drv.shift('Down'); drv.key('Delete'); drv.settle(.3)
    tc.assertEqual(state(drv, 'input')['text'].split('\n')[1:], ['Si\t14\t14\t25', 'O\t8\t8\t25', 'Te\t52\t52\t25'])
    atom, extra = columns_of(v)
    choose(drv, 'input', atom, 0); choose(drv, 'input', extra, 3)
    drv.click('#paste-dialog .map-confirm'); drv.settle(.3)
    rows = apply_and_read(tc, drv, 'input')
    tc.assertEqual({r[0].split(' ')[0]: tuple(r[1:4]) for r in rows},
                   {'Si': ('14', '14', '27'), 'O': ('8', '8', '34'), 'Te': ('52', '52', '8')}, rows)
    out['deleted'] = rows
    # a copied (added) line: the element is there twice → neither copy is filled, applying waits
    v = fresh()
    drv.click('#paste-text'); drv.ctrl('Home'); drv.key('Down', 4); drv.key('Home'); drv.shift('End'); drv.ctrl('c')
    drv.key('End'); drv.key('Enter'); drv.ctrl('v'); drv.settle(.3)
    tc.assertEqual(state(drv, 'input')['text'].split('\n')[4:], ['Te\t52\t52\t25', 'Te\t52\t52\t25'])
    choose(drv, 'input', atom, 0)
    tc.assertIn('Te Norm. atomic 25(캡처 원본 행과 연결 안 됨)', drv.page('inspect')['ask'] or '')
    drv.click('#ask-dialog .ask-yes'); drv.settle(.4)
    choose(drv, 'input', extra, 3)
    drv.click('#paste-dialog .map-confirm'); drv.settle(.3)
    v = state(drv, 'input')
    tc.assertEqual(v['text'].split('\n')[1:], ['Si\t14\t14\t27', 'O\t8\t8\t34', 'Fe\t26\t26\t31', 'Te\t52\t52\t', 'Te\t52\t52\t'], v)
    tc.assertTrue(v['applyDisabled'], v)
    out['duplicate_held'] = v['state']['why']
    drv.key('Escape'); drv.settle(.4)
    after = drv.page('inspect')
    tc.assertEqual(after['rows'][0][:2], ['Fe · 철 / Iron', '12.5'])            # the sample was not touched
    # 취소 of a change that would replace a typed value: preview and choices stay
    v = fresh()
    edit_cell(drv, 'input', 2, 3, '26', v['text'])                              # O Atom 25 → 26 by hand
    before = state(drv, 'input')
    atom, extra = columns_of(v)
    choose(drv, 'input', atom, 0)
    tc.assertIn('O Norm. atomic 26', drv.page('inspect')['ask'] or '', 'the typed value is named before it goes')
    drv.key('Escape'); drv.settle(.4)
    v = state(drv, 'input')
    tc.assertEqual((v['text'], v['state']['roles'], v['state']['confirmed']),
                   (before['text'], before['state']['roles'], before['state']['confirmed']))
    out['cancel_kept'] = True
    drv.key('Escape'); drv.settle(.3)


# ---------------------------------------------------------------- closing an unchecked capture
CANCEL = {'input': '#paste-cancel', 'normal': '#cmp-paste-cancel', 'defect': '#cmp-paste-cancel'}


def samples_now(drv, where):
    v = drv.page('inspect')
    if where == 'input':
        return v['rows']
    return [c for c in v['cmp'] if c['role'] == where][0]['rows']


def reopen_unconfirmed(tc, drv, report, img):
    """미확인 캡처를 취소·Esc로 닫고 같은 버튼으로 다시 열어도 그 표는 남지 않고 적용되지 않음."""
    out = report.setdefault('reopen', {})
    for where in ('input', 'normal', 'defect'):
        if where == 'input':
            drv.page('go', page='input')
            drv.page('setup_input', rows=[], mode='simple')          # empty sample: no overwrite question either
        else:
            drv.page('go', page='compare')
            drv.page('compare_apply', text='Si\t46.74\nO\t53.26', target=0)
            drv.page('compare_apply', text='Si\t40\nO\t60', target=1)
        opener, dialog, textbox, apply, key = PLACES[where]
        for how in ('cancel', 'Escape'):
            before = samples_now(drv, where)
            v = read_capture(drv, where, img)
            tc.assertTrue(v['applyDisabled'], v)                       # unchecked
            if how == 'cancel':
                drv.click(CANCEL[where])
            else:
                drv.key('Escape')
            drv.settle(.4)
            drv.click(opener); drv.settle(.5)
            v = drv.page('inspect')[key]
            tc.assertTrue(v['open'])
            tc.assertEqual((v['text'], v['state']), ('', None), (where, how, v))   # nothing of the capture is left
            drv.click(apply); drv.settle(.6)
            v = drv.page('inspect')
            tc.assertEqual(samples_now(drv, where), before, (where, how))
            tc.assertTrue(v[key]['open'] or v['error'], v)
            if v[key]['open']:
                drv.click(CANCEL[where]); drv.settle(.3)
            out[f'{where}_{how}'] = 'not applied'
        # a capture closed while still being read does not come back
        before = samples_now(drv, where)
        drv.click(opener); drv.settle(.5)
        drv.set_clipboard_image(img)
        drv.click(dialog + ' .capture-drop b'); drv.ctrl('v'); drv.settle(.3)
        drv.key('Escape'); drv.settle(6)
        drv.click(opener); drv.settle(.5)
        v = drv.page('inspect')[key]
        tc.assertEqual((v['text'], v['state']), ('', None), (where, 'late OCR', v))
        drv.click(CANCEL[where]); drv.settle(.3)
        tc.assertEqual(samples_now(drv, where), before)
        # a table typed by hand still applies
        drv.click(opener); drv.settle(.5)
        drv.click(textbox); drv.ctrl('a'); drv.key('Backspace')
        drv.type('Si,41'); drv.key('Enter'); drv.type('O,59'); drv.settle(.3)
        rows = apply_and_read(tc, drv, where)
        tc.assertEqual([r[:2] for r in rows], [['Si · 규소(실리콘) / Silicon', '41'], ['O · 산소 / Oxygen', '59']], rows)
        out[f'{where}_typed'] = rows
    drv.page('go', page='input')


# ---------------------------------------------------------------- late answers after the box was closed
OLD_TABLE = 'Fe\t60\nO\t40'
WANT_41 = [['Si · 규소(실리콘) / Silicon', '41'], ['O · 산소 / Oxygen', '59']]


def open_box(drv, where):
    drv.click(PLACES[where][0]); drv.settle(.5)


def type_new_table(drv, where):
    drv.click(PLACES[where][2]); drv.ctrl('a'); drv.key('Backspace')
    drv.type('Si,41'); drv.key('Enter'); drv.type('O,59'); drv.settle(.3)


TABLE = 'Si\t41\nO\t59'
ANSWER = {'kind': 'text', 'text': 'Si\t41\r\nO\t59\r\n'}
NEW_TYPED = [['Fe · 철 / Iron', '32'], ['O · 산소 / Oxygen', '68']]
CANCEL_BUTTON = {'input': '#paste-cancel', 'normal': '#cmp-paste-cancel', 'defect': '#cmp-paste-cancel'}


def paste_cases(tc, drv, where, out, first=False):
    """What a person does around one Ctrl+V: each ends with the table in once (or with only the new typed table).
    The cases marked 'regression' replay, with delays set by the page's check hooks, the orders that wrote twice
    before: the browser's own paste of that key press held back past a click / End / Esc and reopening."""
    _, dialog, text, _, key = PLACES[where]
    box = dialog + ' .capture-drop b'

    def hooks(**args):
        drv.page('clip_script', **{'answers': [], **args})

    def look():
        v = drv.page('inspect')[key]
        return v, [w.split('@')[0] for w in (v.get('work') or [])]

    def ends_once(case, want=TABLE, rows=WANT_41):
        v, work = look()
        tc.assertEqual((v['text'], v['state'], v.get('guard')), (want, None, None), (where, case, work))
        out[f'{where}:{case}'] = work[-6:]
        drv.page('clip_script', answers=[])
        got = apply_and_read(tc, drv, where)
        tc.assertEqual([r[:2] for r in got], rows, (where, case, got))

    def start():
        prepare(drv, where); open_box(drv, where)
        v = drv.page('inspect')[key]
        tc.assertEqual((v['text'], v.get('guard')), ('', None), (where, 'box opened again', v))

    def type_new():   # into the box as it is when opened again (it should be empty), the caret at the end
        drv.click(text); drv.ctrl('End'); drv.type('Fe,32'); drv.key('Enter'); drv.type('O,68')

    if first:   # right after the capture table was thrown away with its own button
        hooks(); drv.set_clipboard_text(TABLE)
        drv.click(box); drv.ctrl('v'); drv.settle(1.2)
        ends_once('after discard: Ctrl+V on the box')
        return
    # a person's orders
    for case, steps in (
            ('Ctrl+V on the box', lambda: (drv.click(box), drv.ctrl('v'))),
            ('Ctrl+V in the text area', lambda: (drv.click(text), drv.ctrl('a'), drv.ctrl('v'))),
            ('Ctrl+V on the box, then click the text area and End',
             lambda: (drv.click(box), drv.ctrl('v'), drv.settle(.8), drv.click(text), drv.key('End'))),
            ('Ctrl+V, then select all and Ctrl+V again',
             lambda: (drv.click(box), drv.ctrl('v'), drv.settle(.8), drv.click(text), drv.ctrl('a'), drv.ctrl('v')))):
        start(); hooks(); drv.set_clipboard_text(TABLE)
        steps(); drv.settle(1.4)
        ends_once(case)
    for case, close in (('Ctrl+V, Esc at once, open again and type', lambda: drv.key('Escape')),
                        ('Ctrl+V, cancel at once, open again and type', lambda: drv.click(CANCEL_BUTTON[where]))):
        start(); hooks(); drv.set_clipboard_text(TABLE)
        drv.click(box); drv.ctrl('v'); close(); open_box(drv, where); type_new(); drv.settle(1.5)
        ends_once(case, 'Fe,32\nO,68', NEW_TYPED)
    # the context menu's Paste in the text area (no key press: the browser's own paste)
    start(); hooks(); drv.set_clipboard_text(TABLE)
    drv.click(text); drv.ctrl('a'); drv.key('Backspace')
    drv.context_paste(text); drv.settle(.8)
    v, work = look()
    if v['text'] == '' and getattr(drv, 'engine', '') == 'qt':
        out[f'{where}:context menu paste'] = 'not reached: no Paste key in this Qt menu (Edge checks it)'
        drv.key('Escape'); drv.key('Escape')
    else:
        ends_once('context menu paste')
    # regression: the browser's paste of that key press held back (orders reported on a433046)
    hold = dict(server_clipboard=True, paste_text=TABLE)
    start(); hooks(answers=[dict(ANSWER, delay=0)], paste_hold=1.25, **hold); drv.set_clipboard_text(TABLE)
    drv.click(box); drv.ctrl('v'); drv.settle(.7); drv.click(text); drv.key('End'); drv.settle(1.4)
    ends_once('regression: late browser paste after click and End')
    for case, wait, delay in (('regression: Esc before the answer, late browser paste', 0, .8),
                              ('regression: Esc after the table came, late browser paste', .6, 0)):
        start(); hooks(answers=[dict(ANSWER, delay=delay)], paste_hold=1.4, **hold); drv.set_clipboard_text(TABLE)
        drv.click(box); drv.ctrl('v'); drv.settle(wait); drv.key('Escape'); open_box(drv, where); type_new(); drv.settle(2)
        ends_once(case, 'Fe,32\nO,68', NEW_TYPED)


def check_untouched_then_apply(tc, drv, where, label):
    v = drv.page('inspect')[PLACES[where][4]]
    tc.assertEqual((v['text'], v['state']), ('Si,41\nO,59', None), (where, label, v))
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


def late_answers(tc, drv, report, image_url):
    """클립보드 응답(글자·그림)이 늦게 와도, 닫았다 다시 연 상자의 새 표(Si 41 / O 59)를 바꾸지 않음."""
    out = report.setdefault('late', {})
    for where in ('input', 'normal', 'defect'):
        for kind in ('text', 'image'):
            for how in ('cancel', 'Escape'):
                prepare(drv, where)
                answer = {'delay': 4, 'kind': 'text', 'text': OLD_TABLE} if kind == 'text' else \
                         {'delay': 4, 'kind': 'image', 'image': image_url}
                drv.page('clip_script', answers=[answer])
                open_box(drv, where)
                drv.click(PLACES[where][1] + ' .capture-clip'); drv.settle(.3)
                if how == 'cancel':
                    drv.click(CANCEL[where])
                else:
                    drv.key('Escape')
                drv.settle(.3)
                open_box(drv, where)
                type_new_table(drv, where)
                drv.settle(4.5 if kind == 'text' else 8)          # the old answer arrives (and a reading would run)
                check_untouched_then_apply(tc, drv, where, f'{kind}/{how}')
                out[f'{where}_{kind}_{how}'] = 'Si 41 / O 59'
        # Ctrl+V that the page never received: the 400 ms fallback must not fire into the reopened box
        prepare(drv, where)
        drv.page('clip_script', answers=[{'delay': 3, 'kind': 'text', 'text': OLD_TABLE}])
        drv.clear_clipboard()
        open_box(drv, where)
        drv.click(PLACES[where][1] + ' .capture-drop b'); drv.ctrl('v'); drv.key('Escape'); drv.settle(.2)
        open_box(drv, where)
        type_new_table(drv, where)
        drv.settle(4)
        check_untouched_then_apply(tc, drv, where, 'Ctrl+V fallback')
        out[f'{where}_ctrlv_fallback'] = 'Si 41 / O 59'
        # typing while a capture is being read: the typing stays, the reading is stopped
        prepare(drv, where)
        drv.page('clip_script', answers=[{'delay': 0, 'kind': 'image', 'image': image_url}], ocr_delay=3)
        open_box(drv, where)
        drv.click(PLACES[where][1] + ' .capture-clip'); drv.settle(.6)
        type_new_table(drv, where)
        drv.settle(8)
        v = drv.page('inspect')[PLACES[where][4]]
        tc.assertIn('직접 입력을 시작해', v['info'] or '', v)
        check_untouched_then_apply(tc, drv, where, 'typing during reading')
        out[f'{where}_typing_wins'] = 'Si 41 / O 59'
        # an ordinary clipboard import still works
        prepare(drv, where)
        drv.page('clip_script', answers=[{'delay': 0, 'kind': 'text', 'text': 'Si\t41\nO\t59'}])
        open_box(drv, where)
        drv.click(PLACES[where][1] + ' .capture-clip'); drv.settle(.6)
        rows = apply_and_read(tc, drv, where)
        tc.assertEqual([r[:2] for r in rows], WANT_41, (where, 'clipboard', rows))
        out[f'{where}_clipboard'] = 'Si 41 / O 59'
    drv.page('clip_script', answers=[])
    drv.page('go', page='input')


# ---------------------------------------------------------------- same box: a pending Ctrl+V, an unchecked table
def same_box(tc, drv, report, conflict_png):
    """같은 창: Ctrl+V 대체 처리 전에 직접 입력하면 그 입력이 남음 · 미확인 캡처 표에 줄바꿈만 더해도 확인 요구가 남음."""
    out = report.setdefault('same_box', {})
    import os
    start = os.environ.get('EDS_SAMEBOX_FROM', '1')             # diagnosis on older code: only the later parts
    from_part3, from_part5 = start == '3', start == '5'
    for where in ('input', 'normal', 'defect'):
      if not (from_part3 or from_part5):
        # 1) Ctrl+V whose clipboard answer is slow (a busy clipboard), then typing: the typing stays
        prepare(drv, where)
        drv.page('clip_script', answers=[{'delay': 1.5, 'kind': 'text', 'text': OLD_TABLE}], server_clipboard=True)
        drv.clear_clipboard()
        open_box(drv, where)
        drv.click(PLACES[where][2]); drv.ctrl('a'); drv.key('Backspace'); drv.settle(.2)
        drv.ctrl('v')
        drv.type('Si,41'); drv.key('Enter'); drv.type('O,59')
        drv.settle(2)
        check_untouched_then_apply(tc, drv, where, 'typing while the Ctrl+V answer is on its way')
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
      if not from_part5:
        # 3) unchecked capture + a slow clipboard request + only a new line typed: still unchecked
        prepare(drv, where)
        drv.page('clip_script', answers=[{'delay': 4, 'kind': 'text', 'text': OLD_TABLE}])
        v = read_capture(drv, where, conflict_png)
        tc.assertTrue(v['applyDisabled'], v)
        table = v['text']
        drv.click(PLACES[where][1] + ' .capture-clip'); drv.settle(.3)
        drv.click(PLACES[where][2]); drv.ctrl('End'); drv.key('Enter'); drv.settle(5)   # the old answer arrives meanwhile
        v = drv.page('inspect')[PLACES[where][4]]
        tc.assertEqual(v['text'], table + '\n', v)
        tc.assertIsNotNone(v['state'], v)
        tc.assertTrue(v['applyDisabled'], v)                     # columns and checks are still asked for
        tc.assertFalse(v['state']['confirmed'])
        drv.click(PLACES[where][3]); drv.settle(.5)               # clicking the locked button does nothing
        tc.assertTrue(drv.page('inspect')[PLACES[where][4]]['open'])
        # checking the columns, then applying: the capture's own numbers
        drv.click(PLACES[where][1] + ' .map-confirm'); drv.settle(.3)
        rows = apply_and_read(tc, drv, where)
        tc.assertEqual([r[:4] for r in rows],
                       [[e, m, m, a] for e, m, a in zip(SIOFETE, ('14', '8', '26', '52'), ('21', '21', '20', '17'))], rows)
        out[f'{where}_newline_keeps_check'] = rows
        # 4) replacing the capture table by a typed one is an explicit button
        prepare(drv, where)
        read_capture(drv, where, conflict_png)
        drv.click(PLACES[where][1] + ' .map-discard'); drv.settle(.3)
        v = drv.page('inspect')[PLACES[where][4]]
        tc.assertEqual((v['text'], v['state']), ('', None), v)
        type_new_table(drv, where)
        rows = apply_and_read(tc, drv, where)
        tc.assertEqual([r[:2] for r in rows], WANT_41, rows)
        out[f'{where}_discard_then_typed'] = 'Si 41 / O 59'
      # 5) an unchecked capture is not replaced by a table coming from Ctrl+V on the capture box, the delayed
      #    Ctrl+V fallback or 'clipboard': only its own button replaces it, then the new table goes in once
      prepare(drv, where)
      drv.page('clip_script', answers=[])
      before = read_capture(drv, where, conflict_png)
      tc.assertTrue(before['applyDisabled'], before)
      def unchanged(how):
          v = drv.page('inspect')[PLACES[where][4]]
          tc.assertEqual(v['text'], before['text'], (how, v))
          tc.assertEqual(v['state'], before['state'], (how, v))     # same columns, still unchecked
          tc.assertTrue(v['applyDisabled'], (how, v))
          tc.assertIn('캡처 표 버리고 직접 입력', v.get('guard') or '', (how, v))
          drv.click(PLACES[where][3]); drv.settle(.4)                  # the locked button does nothing
          tc.assertTrue(drv.page('inspect')[PLACES[where][4]]['open'], how)
      drv.set_clipboard_text('Si\t41\nO\t59')
      drv.click(PLACES[where][1] + ' .capture-drop b'); drv.ctrl('v'); drv.settle(1.5)
      unchanged('Ctrl+V on the capture box')
      drv.page('clip_script', answers=[{'delay': .8, 'kind': 'text', 'text': 'Si\t41\r\nO\t59\r\n'}], server_clipboard=True)
      drv.clear_clipboard()                                            # read through this program, slowly
      drv.click(PLACES[where][1] + ' .capture-drop b'); drv.ctrl('v'); drv.settle(1.5)
      unchanged('Ctrl+V read through the program')
      drv.page('clip_script', answers=[{'delay': 0, 'kind': 'text', 'text': 'Si\t41\r\nO\t59\r\n'}])
      drv.click(PLACES[where][1] + ' .capture-clip'); drv.settle(1.5)
      unchanged("'clipboard' button")
      drv.click(PLACES[where][2]); drv.ctrl('End'); drv.key('Enter'); drv.settle(.4)   # editing still allowed
      v = drv.page('inspect')[PLACES[where][4]]
      tc.assertEqual((v['text'], v['state']['confirmed'], v['applyDisabled']), (before['text'] + '\n', False, True), v)
      # Esc, then open again at once: an empty box, without the last box's picture, columns or warning
      drv.key('Escape'); open_box(drv, where)
      v = drv.page('inspect')[PLACES[where][4]]
      tc.assertEqual((v['open'], v['text'], v['state'], v.get('guard'), v['info']), (True, '', None, None, None), v)
      drv.key('Escape'); drv.settle(.3)
      # replacing it: its own button, then one Ctrl+V puts the table in once
      read_capture(drv, where, conflict_png)
      drv.click(PLACES[where][1] + ' .map-discard'); drv.settle(.3)
      paste_cases(tc, drv, where, report.setdefault('paste_cases', {}), first=True)
      out[f'{where}_unchecked_kept_until_discard'] = 'Si 41 / O 59'
      paste_cases(tc, drv, where, report.setdefault('paste_cases', {}))
      out[f'{where}_one_table_per_action'] = 'ok'
    drv.page('clip_script', answers=[])
    drv.page('go', page='input')
