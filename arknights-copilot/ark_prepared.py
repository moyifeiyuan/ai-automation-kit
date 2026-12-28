"""在已核对关卡的编队页运行一份本地作业，不清空编队。"""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_firstclear as ark
import argparse, json, subprocess, time, hashlib
import cv2
import numpy as np

ADB_FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

def raw_frame():
    raw = subprocess.check_output([ark.ADB, '-s', ark.ADDRESS, 'exec-out', 'screencap', '-p'],
                                  timeout=10, creationflags=ADB_FLAGS, stderr=subprocess.PIPE)
    if not raw:
        raise RuntimeError('截图为空')
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None or img.shape[1] * 9 != img.shape[0] * 16:
        raise RuntimeError('截图异常或不是横屏 16:9')
    return img


def frame():
    return cv2.resize(raw_frame(), (1280,720), interpolation=cv2.INTER_AREA)

def score(img, name, box):
    x,y,w,h = box
    template = cv2.imdecode(np.fromfile(ark.MAA_DIR/'resource/template'/name, dtype=np.uint8), 1)
    if template is None:
        raise RuntimeError('缺少 MAA 识别模板 ' + name)
    return float(cv2.minMaxLoc(cv2.matchTemplate(img[y:y+h,x:x+w],template,cv2.TM_CCOEFF_NORMED))[1])

def mode(img):
    scores = {k:score(img, 'Battle/StartButton/BattleStart'+k+'.png', (989,318,232,374))
              for k in ('Exercise','Normal','Raid')}
    return next((k for k,v in scores.items() if v>.88 and all(s<v-.10 for m,s in scores.items() if m!=k)),None)

def shot(path,img):
    cv2.imencode('.png',img)[1].tofile(path)

def run(code,plan,kind,start):
    from rapidocr_onnxruntime import RapidOCR
    import re
    code=code.upper()
    if not re.fullmatch(r'[A-Z0-9-]+',code): raise ValueError('关卡编号格式有误')
    sid,title=ark.stage_id(code)
    raw=plan.read_bytes()
    data=json.loads(raw)
    ark.validate(data,sid)
    if any(a.get('type', '').lower() in ('checkifstartover', '检查重开') for a in data['actions']):
        raise ValueError('单局模式拒绝包含重开指令的作业')
    if kind=='Raid' and data.get('difficulty') not in (2,3):
        raise ValueError('作业没有声明支持突袭')
    if kind!='Raid' and data.get('difficulty')==2:
        raise ValueError('突袭专用作业')
    fingerprint=hashlib.sha256(raw).hexdigest()
    print(code,title,kind,len(data['actions']),'条指令',fingerprint[:12])
    print('请自行核对关卡和技能。编队页只能识别模式。')
    if not start:
        print('预览结束。未连接模拟器。')
        return True
    ark.WORK.mkdir(exist_ok=True)
    if kind!='Exercise' and any((p/'verified.json').exists() for p in ark.WORK.glob(f'{code}_*_{kind}_*')):
        raise RuntimeError('已有本模式成功记录，拒绝重复启动')
    ocr=RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)
    out=ark.WORK/f'{code}_{fingerprint[:12]}_{kind}_{time.time_ns()}'
    out.mkdir()
    m=ark.Maa()
    if mode(frame())!=kind:
        raise RuntimeError('编队页作战类型不匹配，拒绝启动')
    ark.save(out/'plan.json',data)
    print('运行记录',out.name,flush=True)
    events=m.run('Copilot',{'is_raid':kind=='Raid','filename':str(out/'plan.json'),'formation':False,
                            'use_sanity_potion':False,'loop_times':1,'support_unit_usage':0},timeout=480)
    ark.save(out/'callbacks.json',events)
    actions=[d.get('details',{}).get('action') for _,d in events if d.get('what')=='CopilotAction']
    print('回调',actions,'等待结算画面',flush=True)
    nodes={ark.node(d) for msg,d in events if msg==20002}
    if 'BattleStart'+kind not in nodes or not any(msg==10002 for msg,_ in events) or any(
            msg in (0,1,10000,10004) for msg,_ in events):
        print(ark.result(events)[1],'请查看模拟器，未确认通关')
        return False
    template='Adverse' if kind=='Raid' else '3'
    for i in range(20):
        im=frame()
        stars=score(im,'Battle/StageDrops/StageDrops-Stars-'+template+'.png',(20,160,550,280))
        accepted = stars >= .86
        if kind != 'Raid':
            two = score(im,'Battle/StageDrops/StageDrops-Stars-2.png',(20,160,550,280))
            accepted = stars >= .88 and stars > two + .012
        if accepted:
            ids=[t[1].strip().upper().replace(' ','') for t in ocr(im[12:165,20:405])[0] or []]
            if code in ids:
                shot(out/'stars.png',im)
                ark.save(out/'verified.json',dict(code=code,mode=kind,score=stars,actions=actions))
                print('已核实结算',code,kind)
                return True
        time.sleep(1)
    print('未确认目标关卡成功，检查现场后再决定是否重试。')
    return False

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('code')
    parser.add_argument('plan',type=Path)
    parser.add_argument('mode',choices=['Exercise','Normal','Raid'])
    parser.add_argument('--start',action='store_true',help='确认当前已在本关编队页，允许启动一局')
    args=parser.parse_args()
    sys.exit(0 if run(args.code,args.plan,args.mode,args.start) else 1)
