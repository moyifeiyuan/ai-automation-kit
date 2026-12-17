# -*- coding: utf-8 -*-
"""把嘉立创 PCB 下单页填好，停在提交之前。永远不点「提交订单」，那一下和付款留给用户。

  order.py <工程目录> eda      从嘉立创EDA 工程生成下单页（用 EDA 专用券走这条）
  order.py <工程目录> gerber   上传 KiCad 出的 Gerber 压缩包（有通用券或自费走这条）
  可加 smt：需要贴片（只把开关选上，BOM/坐标文件在后面的贴片页面里传）
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eda import Eda, J, sync_playwright  # noqa: E402

ORDER_URL = "https://www.jlc.com/newOrder/#/pcb/pcbPlaceOrder"

FIND = """([label, opt]) => {
  // 只认表单里的行标题（label.pull-left），左侧导航和右侧"订单检查"抽屉里的同名文字不算
  const lab = [...document.querySelectorAll('label.pull-left')].find(e => e.offsetParent && !e.closest('.el-drawer__wrapper')
      && e.innerText.trim().replace(/\\s+/g, ' ') == label);
  if (!lab) return null;
  const row = lab.parentElement;
  // 选项多是 <button> 文字 <svg/></button>，不是纯文本叶子：取文字以 opt 开头的最内层可见元素
  const hit = e => e !== lab && !lab.contains(e) && e.offsetParent && e.innerText && e.innerText.trim().startsWith(opt);
  const o = [...row.querySelectorAll('*')].find(e => hit(e) && ![...e.children].some(hit));
  if (!o) return null;
  o.scrollIntoView({block: 'center'}); const r = o.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2];
}"""


def close_drawer(pg):
    try:
        pg.locator(".el-drawer__wrapper:visible .el-drawer__close-btn").first.click(timeout=1500)
        pg.wait_for_timeout(600)
    except Exception:
        pass


def pick(pg, label, opt):
    """在名为 label 的那一行里点以 opt 开头的选项。"""
    if not pg.evaluate(FIND, [label, opt]):
        return False
    pg.wait_for_timeout(400)
    xy = pg.evaluate(FIND, [label, opt])        # 滚动之后重新取坐标
    pg.mouse.click(*xy)
    pg.wait_for_timeout(1000)
    settle(pg)
    return True


def settle(pg):
    """处理点选项后弹出来的框：品质赔付的说明框选"常规处理"，其余的点确认/我知道了。"""
    for _ in range(3):
        dlgs = [d for d in pg.locator(".el-dialog__wrapper").all() if d.is_visible()]
        if not dlgs:
            return
        d = dlgs[-1]
        done = False
        for text in ("按标准合约常规处理", "确认", "确定", "我知道了", "知道了"):
            loc = d.locator("button, .el-button, [class*=btn]").filter(has_text=text)
            if loc.count():
                try:
                    loc.last.scroll_into_view_if_needed(timeout=2000)
                    loc.last.click(timeout=3000)
                    done = True
                    break
                except Exception:
                    pass
        if not done:
            try:
                d.locator(".el-dialog__headerbtn").first.click(timeout=2000)
            except Exception:
                pg.keyboard.press("Escape")
        pg.wait_for_timeout(800)


def main(proj, mode, smt):
    sys.stdout.reconfigure(encoding="utf-8")
    bdir = os.path.join(proj, "build")
    with sync_playwright() as pw:
        e = Eda(pw)
        ctx = e.b.contexts[0]
        if mode == "resume":                      # 接着填已经打开的下单页
            pg = [x for c in e.b.contexts for x in c.pages if "filePreverifyUUID" in x.url][-1]
            pg.bring_to_front()
        elif mode == "eda":
            st = json.load(open(os.path.join(bdir, "eda.json"), encoding="utf-8"))
            if st.get("drc") not in (0, None) and st.get("drc"):
                raise SystemExit(f"嘉立创EDA 的 DRC 还有 {st['drc']} 处没过，先解决")
            cur = e.run("const c = await eda.dmt_Project.getCurrentProjectInfo(); return c ? c.uuid : null;")
            if cur != st["project"]:              # 下单链接取的是当前打开的工程，必须先切过去
                try:
                    e.run(f"eda.dmt_Project.openProject({J(st['project'])}); await sleep(500); return 1;", 20)
                except Exception:
                    pass
                e.pg.wait_for_timeout(8000)
                cur = e.run("const c = await eda.dmt_Project.getCurrentProjectInfo(); return c ? c.uuid : null;")
                if cur != st["project"]:
                    raise SystemExit(f"打不开工程 {st['project']}（当前 {cur}）")
            e.run(f"await eda.dmt_EditorControl.openDocument({J(st['pcb'])}); await sleep(3000); return 1;", 40)
            url = e.run("return await eda.pcb_ManufactureData.getPcbOrderUrl();", 180)
            if not url:
                raise SystemExit("嘉立创EDA 没给出下单链接（下单检查没过）")
            pg = ctx.new_page()
            pg.goto(url, wait_until="domcontentloaded")
        else:
            order = json.load(open(os.path.join(bdir, "fab", "order.json"), encoding="utf-8"))
            pg = ctx.new_page()
            pg.goto(ORDER_URL, wait_until="domcontentloaded")
            pg.wait_for_timeout(8000)
            # 网页版下单是先填参数，点「提交订单」之后才让传文件；所以这里手填尺寸，文件留到用户提交时传
            try:
                pg.locator(".el-dialog__wrapper:visible").get_by_text("FR-4", exact=True).first.click(timeout=5000)
            except Exception:
                pass
            pg.wait_for_timeout(2500)
            pg.fill("input[placeholder='长']", f"{order['w'] / 10:g}"); pg.keyboard.press("Tab")
            pg.fill("input[placeholder='宽']", f"{order['h'] / 10:g}"); pg.keyboard.press("Tab")
            pg.wait_for_timeout(800)
        for _ in range(40):                       # 等表单真正渲染出来
            if (mode == "gerber" or "filePreverifyUUID" in pg.url) and pg.evaluate(FIND, ["出货方式", "单片"]):
                break
            pg.wait_for_timeout(1500)
        pg.wait_for_timeout(2000)
        if "pcbPlaceOrder" not in pg.url or (mode != "gerber" and "filePreverifyUUID" not in pg.url):
            pg.screenshot(path=os.path.join(bdir, "order.png"))
            raise SystemExit(f"没进到下单页（{pg.url[:90]}），看 build/order.png；可能没登录 jlc.com")

        settle(pg)
        close_drawer(pg)
        log = []
        if mode == "gerber":
            lay = str(order.get("layers", 2))
            log.append(f"板子层数 -> {lay}: {'已选' if pick(pg, '板子层数', lay) else '没找到'}")
            try:                                  # 数量：点开输入框，在展开的数字面板里点 5
                row = pg.locator("#pcbNumber >> visible=true").first
                row.scroll_into_view_if_needed(timeout=3000)
                if not row.get_by_text("5", exact=True).first.is_visible():
                    row.locator("input").first.click(timeout=3000)
                    pg.wait_for_timeout(1000)
                row.get_by_text("5", exact=True).first.click(timeout=3000)
                pg.wait_for_timeout(800)
                val = row.locator("input").first.input_value()
                log.append(f"板子数量 -> 5: {'已选' if val.strip() == '5' else '实际是 ' + val}")
            except Exception as ex:
                log.append("板子数量 -> 5: 没选上，" + str(ex)[:60])
            settle(pg)
        wants = [("出货方式", "单片"), ("确认生产稿", "不需要"), ("焊盘喷镀", "有铅喷锡"), ("板上加标志", "加嘉立创客编"), ("是否需要磨边", "不需要"),
                 ("品质赔付服务", "按标准合同常规处理"), ("是否SMT贴片", "需要" if smt else "不需要")]
        if not smt:
            wants.append(("是否开钢网", "不需要"))
        # 手动确认：审核通过后不会自动扣款，付款由用户自己来
        wants += [("确认订单方式", "手动确认订单"), ("发货方式", "不同交期订单一起发货"), ("选择快递", "京东特惠快递")]
        for lab, opt in wants:
            log.append(f"{lab} -> {opt}: {'已选' if pick(pg, lab, opt) else '没找到'}")
        settle(pg)
        pg.wait_for_timeout(1500)
        pick(pg, "选择快递", "京东特惠快递")          # 运费要等前面的选项算完才出来，最后再点一次
        pg.get_by_text("检查订单", exact=True).first.click(force=True)
        pg.wait_for_timeout(3000)
        t = pg.evaluate("document.body.innerText")
        lines = [x.strip() for x in t.split("\n")]
        summary = {}
        for k in ["板子层数", "板子尺寸", "板子数量", "出货方式", "成品板厚", "阻焊颜色", "焊盘喷镀", "确认生产稿", "品质赔付服务",
                  "交期", "是否需要SMT", "是否需要钢网", "板上加标志", "确认订单方式", "发货方式", "快递方式", "收货地址"]:
            hit = [x for x in lines if x.startswith(k + "\t")]
            if hit:
                summary[k] = hit[0].split("\t", 1)[1]
        todo = [lines[i - 1] for i, x in enumerate(lines) if x == "去填写"]
        price = re.search(r"预估支付总价[^¥￥]{0,40}([¥￥]\s*[\d.]+)", t)
        coupon = sorted(set(re.findall(r"[^\n]{0,25}(?:优惠券|免费券|专用券|通用券)[^\n]{0,25}", t)))[:6]
        pg.screenshot(path=os.path.join(bdir, "order.png"))
        res = {"url": pg.url, "填表": log, "订单摘要": summary, "还要用户填的": todo, "预估总价": price.group(1) if price else None, "券相关": coupon}
        json.dump(res, open(os.path.join(bdir, "order_result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        print("已停在提交之前。核对无误后由用户自己点「提交订单」并付款。")
        if mode == "gerber":
            print("提交时页面会让上传文件，选这个:", order["gerber"])


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1]), sys.argv[2], "smt" in sys.argv[3:])
