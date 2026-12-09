import os
import uuid
from datetime import datetime
from html import escape
from pathlib import Path
from .safe_output import check_output
from urllib.parse import quote


def write_index(project, names):
    """Create an offline, portable index of this project's original and output files."""
    target=check_output(project.folder/'분석_결과_목록.html',(),project)
    def link(path):
        try:
            href=quote(path.relative_to(project.folder).as_posix(),safe='/')
        except ValueError:
            href=path.as_uri()
        label=escape(path.name)
        if not path.is_file():
            return f'{label} (경로 확인)'
        return f'<a href="{escape(href,quote=True)}">{label}</a>'
    result_rows=[]
    for path,tool,stamp in project.results():
        when=datetime.fromtimestamp(stamp).strftime('%Y-%m-%d %H:%M') if stamp else '경로 확인'
        result_rows.append(f'<tr><td>{escape(names.get(tool,tool))}</td><td>{link(path)}</td><td>{when}</td></tr>')
    originals=''.join(f'<li>{link(path)}</li>' for path in project.inputs())
    title=escape(project.name)
    now=datetime.now().strftime('%Y-%m-%d %H:%M')
    table=''.join(result_rows) or '<tr><td colspan="3">저장된 결과가 없습니다.</td></tr>'
    html=f"""<!doctype html><html lang="ko"><meta charset="utf-8"><title>{title} · 분석 결과 목록</title>
<style>body{{font:15px/1.6 'Malgun Gothic',sans-serif;color:#183b47;max-width:900px;margin:3rem auto;padding:0 1.5rem}}table{{width:100%;border-collapse:collapse}}td,th{{border-bottom:1px solid #ccd6d9;text-align:left;padding:.6rem}}th{{background:#eff4f4}}a{{color:#12546c}}small{{color:#435860}}</style>
<h1>{title}</h1><small>분석 결과 목록 · {now} 생성</small><h2>분석 결과 {len(result_rows)}개</h2>
<table><thead><tr><th>분석 도구</th><th>결과 파일</th><th>저장 시각</th></tr></thead><tbody>{table}</tbody></table>
<h2>원본 파일</h2><ul>{originals or '<li>등록한 파일이 없습니다.</li>'}</ul></html>"""
    temp=target.with_name('.'+uuid.uuid4().hex+'.tmp')
    try:
        temp.write_text(html,encoding='utf-8')
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target
