from pathlib import Path
from datetime import datetime
import os
import sys
import uuid

from suite.core import load_context, Project
from app_server import Application,main
from eds_engine import InputError,parse_table


class ProjectEDS(Application):
    def __init__(self,directory):
        super().__init__(directory)
        self.context=load_context()
        self.output=Path(self.context['output_dir'])
        self.tables=[Path(p) for p in self.context['inputs'] if Path(p).suffix.lower() in {'.csv','.tsv','.txt'}]

    def project_tables(self):
        self.tables=[p for p in Project(self.context['project_dir']).inputs() if p.suffix.lower() in {'.csv','.tsv','.txt'}]
        return [dict(index=i,name=p.name,path=str(p)) for i,p in enumerate(self.tables)]

    def route(self,action,params):
        if action=='project_tables':
            return self.project_tables()
        if action=='project_table':
            self.project_tables()
            if 'path' in params:
                try:
                    index=self.tables.index(Path(params['path']))
                except ValueError as exc:
                    raise InputError('이 원본이 분석 건에서 제외되었습니다.') from exc
            else:
                index=params.get('index')
            if type(index) is not int or not 0<=index<len(self.tables):
                raise InputError('등록한 원본 표를 선택하세요.')
            path=self.tables[index]
            if not path.is_file() or path.stat().st_size>1000000:
                raise InputError('원본 경로와 용량(1 MB 이하)을 확인하세요.')
            data=path.read_bytes()
            try:
                content=data.decode('utf-8-sig')
            except UnicodeDecodeError:
                content=data.decode('cp949')
            result=parse_table(content)
            return dict(result,sample=path.stem)
        result=super().route(action,params)
        if action=='init':
            result['analysis_project']=self.context['name']
            result['project_tables']=self.project_tables()
        if action in ('export','comparison_export'):
            now=datetime.now().strftime('%Y%m%d_%H%M%S')
            name=Path(result['filename'])
            dest=self.output/f'{name.stem}_{now}_{uuid.uuid4().hex[:8]}{name.suffix}'
            temp=self.output/('.'+uuid.uuid4().hex+'.tmp')
            try:
                content=result['content']
                data=(content.lstrip('\ufeff').encode('utf-8-sig') if name.suffix=='.csv'
                      else content.encode('utf-8'))
                temp.write_bytes(data)
                temp.replace(dest)
            finally:
                temp.unlink(missing_ok=True)
            return {'project_file':dest.name}
        return result


if __name__=='__main__':
    ctx=load_context()
    args=['--data-dir',str(Path(ctx['project_dir'])/'.analysis'/'eds'),'--ready-file',ctx['ready_file']]
    if len(sys.argv) in (3,5) and sys.argv[1]=='--panel':
        # Edge (as the standalone EDS used) when this PC has it; the bundled browser engine otherwise
        # or when asked ('--engine qt', the panel's second try).
        engine=sys.argv[4] if len(sys.argv)==5 and sys.argv[3]=='--engine' else os.environ.get('EDS_VIEW_ENGINE','auto')
        serve=lambda:main(args+['--no-browser','--hosted'],application_class=ProjectEDS)
        if engine!='qt':
            import edge_view
            if engine=='edge' or edge_view.find_edge():
                raise SystemExit(edge_view.run(int(sys.argv[2]),ctx,serve))
        from embedded_view import run
        raise SystemExit(run(int(sys.argv[2]),ctx,serve))
    # '--browser': the same page in the PC's default browser (fallback when the embedded view cannot run).
    extra=[a for a in sys.argv[1:] if a!='--browser']
    main(args+extra,application_class=ProjectEDS)
