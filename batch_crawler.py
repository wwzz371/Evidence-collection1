import warnings
# 忽略烦人的弃用警告
warnings.filterwarnings("ignore", category=DeprecationWarning)
import asyncio
import random
import os
from urllib.parse import urljoin, urlparse, urlunparse
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError
import sys

# 引入你的固证脚本类
from evidence_collector import WebEvidenceCollector

# =================配置区域=================
TARGETS_FILE = "targets.txt"  # 目标列表文件
RESULTS_DIR = "results" # <--- 新增：定义结果保存的文件夹名称
MASTER_OUTPUT_FILE = "total_assets.txt"  # 汇总所有发现的URL，用于最终截图
CONCURRENCY_LIMIT = 5
MIN_DELAY = 0.5
MAX_DELAY = 1.5

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
]


class AsyncCrawler:
    def __init__(self, start_url, output_filename, max_concurrency=5):
        self.start_url = start_url
        self.output_filename = output_filename
        self.domain = urlparse(start_url).netloc
        self.visited = set()
        self.found_urls = set()
        self.queue = asyncio.Queue()
        self.max_concurrency = max_concurrency
        self.active_workers = 0

    def get_random_ua(self):
        return random.choice(USER_AGENTS)

    def normalize_url(self, url):
        try:
            parsed = urlparse(url)
            if parsed.scheme not in ['http', 'https']: return None
            path = parsed.path.rstrip('/') if len(parsed.path) > 1 else parsed.path
            clean_url = urlunparse((parsed.scheme, parsed.netloc, path, parsed.params, parsed.query, ''))
            return clean_url
        except:
            return None

    def is_internal_link(self, url):
        return self.domain in urlparse(url).netloc

    def is_valid_extension(self, url):
        invalid_exts = ['.jpg', '.jpeg', '.png', '.gif', '.pdf', '.doc', '.docx', '.css', '.js', '.zip', '.rar']
        path = urlparse(url).path.lower()
        return not any(path.endswith(ext) for ext in invalid_exts)

    async def fetch_page(self, context, url):
        page = None
        new_links = []
        try:
            page = await context.new_page()
            await asyncio.sleep(random.uniform(MIN_DELAY, MAX_DELAY))
            try:
                await page.goto(url, timeout=20000, wait_until='domcontentloaded')
            except Exception:
                return []

            hrefs = await page.eval_on_selector_all('a', 'elements => elements.map(e => e.href)')

            for href in hrefs:
                if not href or href.startswith(('javascript:', 'mailto:', '#')): continue
                absolute_url = urljoin(url, href)
                clean_url = self.normalize_url(absolute_url)

                if clean_url and clean_url not in self.found_urls:
                    self.found_urls.add(clean_url)
                    if self.is_internal_link(clean_url) and self.is_valid_extension(clean_url):
                        if clean_url not in self.visited:
                            new_links.append(clean_url)

            print(f"   └── [200 OK] {url} | 新发现: {len(new_links)} 个")
            return new_links

        except Exception as e:
            return []
        finally:
            if page: await page.close()

    async def worker(self, context):
        while True:
            try:
                url = await self.queue.get()
            except asyncio.QueueEmpty:
                break
            self.active_workers += 1
            try:
                if url in self.visited: continue
                self.visited.add(url)
                links = await self.fetch_page(context, url)
                for link in links:
                    if link not in self.visited: await self.queue.put(link)
            finally:
                self.queue.task_done()
                self.active_workers -= 1

    async def run(self):
        print(f"\n🚀 [开始爬取任务] 目标: {self.start_url}")
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            #context = await browser.new_context(user_agent=self.get_random_ua())
            # 创建一个上下文，注入随机 UA，并【忽略 HTTPS 证书错误】
            context = await browser.new_context(
                user_agent=self.get_random_ua(),
                ignore_https_errors=True  # <--- 关键是加这一行！
            )
            await self.queue.put(self.start_url)

            tasks = [asyncio.create_task(self.worker(context)) for _ in range(self.max_concurrency)]
            await self.queue.join()
            for task in tasks: task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await browser.close()

        print(f"🏁 [任务完成] {self.domain} | 共发现: {len(self.found_urls)} 个链接")
        self.save_individual_file()
        return self.found_urls

    def save_individual_file(self):
        """保存单个目标的爬取结果"""
        sorted_urls = sorted(list(self.found_urls))
        with open(self.output_filename, 'w', encoding='utf-8') as f:
            for url in sorted_urls:
                f.write(url + '\n')
        print(f"💾 单域结果已保存至: {self.output_filename}")


# ================= 辅助函数 =================
def sanitize_filename(url):
    """将 URL 转换为合法的文件名"""
    parsed = urlparse(url)
    name = parsed.netloc.replace('www.', '').replace('.', '_').replace(':', '')
    return f"assets_{name}.txt"


def start_evidence_collection(url_file):
    """调用 evidence_collector 进行截图"""
    print("\n" + "=" * 50)
    print("📸 正在启动自动化固证流程 (Evidence Collection)...")
    print("=" * 50)

    urls = []
    if os.path.exists(url_file):
        with open(url_file, 'r', encoding='utf-8') as f:
            urls = [line.strip() for line in f.readlines() if line.strip()]

    if not urls:
        print("❌ 没有可用的 URL 进行截图。")
        return

    print(f"📊 待截图总数: {len(urls)} 个")

    # 防止截图太多卡死，这里可以加切片，比如 urls[:100] urls[:10] urls全部调用
    # 如果你想全部跑，就直接传 urls

    try:
        collector = WebEvidenceCollector(task_name="Batch_Crawl_Evidence", operator="Auto_Bot")
        collector.run(urls)
    except Exception as e:
        print(f"❌ 固证脚本调用失败: {e}")


# ================= 主流程逻辑 (结果保存到 results 文件夹) =================
async def main_batch_process():
    """
    第一阶段：只负责爬取，结果保存到 results 文件夹，并返回总清单路径
    """
    # 1. 检查目标列表
    if not os.path.exists(TARGETS_FILE):
        print(f"❌ 错误: 找不到 {TARGETS_FILE}，请先创建并填入目标 URL。")
        return None

    # 2. 【关键】自动创建 results 文件夹
    if not os.path.exists(RESULTS_DIR):
        os.makedirs(RESULTS_DIR)
        print(f"📁 已创建结果目录: {RESULTS_DIR}")

    with open(TARGETS_FILE, 'r', encoding='utf-8') as f:
        targets = [line.strip() for line in f.readlines() if line.strip().startswith('http')]

    print(f"📋 读取到 {len(targets)} 个目标网站，准备开始批量爬取...")

    all_discovered_assets = set()

    # 3. 循环处理每个目标
    for i, target in enumerate(targets, 1):
        print(f"\n>>> 正在处理第 {i}/{len(targets)} 个目标: {target}")

        # 生成文件名（例如 assets_baidu_com.txt）
        filename = sanitize_filename(target)

        # 【关键】拼接完整路径：results/assets_baidu_com.txt
        full_output_path = os.path.join(RESULTS_DIR, filename)

        # 实例化爬虫 (传入新的路径)
        # 注意：这里会使用你之前在类里改好的 ignore_https_errors 配置
        crawler = AsyncCrawler(target, full_output_path, max_concurrency=CONCURRENCY_LIMIT)
        found_urls = await crawler.run()

        # 汇总到总集合
        all_discovered_assets.update(found_urls)

    # 4. 保存总汇总文件
    print("\n" + "-" * 50)
    print("✅ 所有目标爬取完毕！正在生成汇总清单...")

    # 【关键】总清单也保存到 results 文件夹
    master_full_path = os.path.join(RESULTS_DIR, MASTER_OUTPUT_FILE)

    sorted_master_list = sorted(list(all_discovered_assets))

    with open(master_full_path, 'w', encoding='utf-8') as f:
        for url in sorted_master_list:
            f.write(url + '\n')

    print(f"💾 总资产清单已保存至: {master_full_path} (共 {len(sorted_master_list)} 条)")

    # 返回完整路径，供后续固证脚本读取
    return master_full_path


# ================= 主程序入口 (逻辑重构) =================
if __name__ == "__main__":
    import warnings

    warnings.filterwarnings("ignore", category=DeprecationWarning)

    # ---------------------------------------------------------
    # 阶段一：异步爬取 (生成 URL 列表)
    # ---------------------------------------------------------
    print("🚀 [阶段一] 启动批量资产发现爬虫...")
    try:
        if hasattr(asyncio, 'WindowsProactorEventLoopPolicy'):
            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

        # 运行爬虫，不需要返回值了，我们后面会重新读取 targets.txt
        asyncio.run(main_batch_process())

    except KeyboardInterrupt:
        print("\n🛑 用户强制中断爬虫任务。")

    # ---------------------------------------------------------
    # 阶段二：同步固证 (按域名分文件夹保存)
    # ---------------------------------------------------------
    print("\n" + "=" * 60)
    user_input = input(f"🚀 [阶段二] 爬取完成。是否按【子文件夹分类】启动固证流程？(y/n): ")

    if user_input.lower() == 'y':
        # 1. 重新读取目标列表，以便按域名分组处理
        if os.path.exists(TARGETS_FILE):
            with open(TARGETS_FILE, 'r', encoding='utf-8') as f:
                targets = [line.strip() for line in f.readlines() if line.strip().startswith('http')]
        else:
            targets = []

        if not targets:
            print("❌ 没有找到目标，无法固证。")
            sys.exit()

        print(f"📂 准备处理 {len(targets)} 个站点的固证任务...\n")

        # 2. 遍历每个目标，单独处理
        for i, target in enumerate(targets, 1):
            # 获取这个目标的“干净”名字，作为文件夹名 (例如: zhichuangmofang_cn)
            domain_folder_name = sanitize_filename(target).replace("assets_", "").replace(".txt", "")

            # 构建对应的 URL 列表文件路径 (由爬虫阶段生成的)
            assets_file_path = os.path.join(RESULTS_DIR, sanitize_filename(target))

            # 构建该目标的专属输出目录: results/zhichuangmofang_cn/
            specific_output_dir = os.path.join(RESULTS_DIR, domain_folder_name)

            print(f"[{i}/{len(targets)}] 正在处理: {target}")
            print(f"   ├── 📄 读取资产列表: {assets_file_path}")
            print(f"   └── 📁 证据保存目录: {specific_output_dir}")

            # 3. 读取该域名的 URL 列表
            current_target_urls = []
            if os.path.exists(assets_file_path):
                with open(assets_file_path, 'r', encoding='utf-8') as f:
                    current_target_urls = [line.strip() for line in f if line.strip()]
            else:
                print(f"   ⚠️ 未找到资产文件，跳过: {assets_file_path}")
                continue

            if not current_target_urls:
                print(f"   ⚠️ URL 列表为空，跳过。")
                continue

            # 4. 调用固证脚本 (传入 specific_output_dir)
            try:
                # 实例化时传入 custom_output_dir
                collector = WebEvidenceCollector(
                    task_name=f"Evidence_{domain_folder_name}",
                    operator="Auto_Bot",
                    custom_output_dir=specific_output_dir  # <--- 关键！传入子文件夹路径
                )

                # 运行固证 (这里可以加 [:20] 限制数量)
                collector.run(current_target_urls)

                print(f"   ✅ {domain_folder_name} 固证完成！\n")

            except Exception as e:
                print(f"   ❌ 固证失败: {e}\n")

        print("🎉 所有任务全部完成！请检查 results 文件夹。")

    else:
        print("👋 流程结束。")
