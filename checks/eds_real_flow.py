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
