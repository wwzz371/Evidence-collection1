import os
import time
import datetime
import logging
import hashlib
import zipfile
import shutil
import math  # <--- 必须导入，用于计算文件大小格式
import socket
import platform
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError


class WebEvidenceCollector:
    """
    电子数据取证固证工具类 (Web Evidence Collector)
    遵循取证标准：获取(Acquisition) -> 封存(Preservation) -> 验证(Validation)
    """

    def __init__(self, task_name, operator="Forensics_User", custom_output_dir=None):
        """
        初始化取证任务
        :param task_name: 任务名称 (如 'Case_2026_001')
        :param operator: 操作员名称
        :param custom_output_dir: [新增] 强制指定输出目录。如果提供，将不再自动生成时间戳文件夹
        """
        self.task_name = task_name
        self.operator = operator
        self.custom_output_dir = custom_output_dir

        # =========================================================
        # 1. 确定基础目录 (Base Directory)
        # =========================================================
        if self.custom_output_dir:
            # 模式 A: 外部指定 (批量爬虫联动模式)
            self.base_dir = self.custom_output_dir
        else:
            # 模式 B: 独立运行模式 (自动生成时间戳)
            self.timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            self.base_dir = f"{self.task_name}_{self.timestamp}"

        # =========================================================
        # 2. 定义内部结构
        # =========================================================
        # 截图/HTML保存目录
        self.evidence_dir = os.path.join(self.base_dir, "Evidence_Files")
        # 屏幕录制保存目录 (关键: 确保视频也存到这里面)
        self.video_dir = os.path.join(self.base_dir, "evidence_videos")
        # 日志文件
        self.log_file = os.path.join(self.base_dir, "process.log")

        # =========================================================
        # 3. 初始化动作
        # =========================================================
        self._init_directories()
        self._setup_logger()

    def _init_directories(self):
        """创建固证所需的文件夹结构"""
        # 创建主目录 (exist_ok=True 防止目录已存在报错)
        if not os.path.exists(self.base_dir):
            os.makedirs(self.base_dir, exist_ok=True)

        # 创建证据目录
        if not os.path.exists(self.evidence_dir):
            os.makedirs(self.evidence_dir, exist_ok=True)

        # 创建视频目录
        if not os.path.exists(self.video_dir):
            os.makedirs(self.video_dir, exist_ok=True)

    def _setup_logger(self):
        """配置日志记录"""
        # 清除之前的 handlers，防止日志重复打印
        logger = logging.getLogger(f"ForensicsLogger_{self.task_name}")
        logger.handlers = []
        logger.setLevel(logging.INFO)

        # 文件处理器
        file_handler = logging.FileHandler(self.log_file, encoding='utf-8')
        file_fmt = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        file_handler.setFormatter(file_fmt)

        # 控制台处理器
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(file_fmt)

        logger.addHandler(file_handler)
        logger.addHandler(console_handler)
        self.logger = logger

    def _get_safe_filename(self, url):
        """将URL转换为安全的文件名"""
        parsed = urlparse(url)
        name = f"{parsed.netloc}{parsed.path}".replace("/", "_").replace(":", "_")
        # 去除问号等非法字符
        name = name.replace("?", "_").replace("&", "_").replace("=", "_")
        return name if len(name) < 80 else name[:80]

    def _format_size(self, size_bytes):
        """辅助函数：将字节转换为易读格式 (KB, MB, GB)"""
        if size_bytes == 0:
            return "0 B"
        size_name = ("B", "KB", "MB", "GB", "TB")
        i = int(math.floor(math.log(size_bytes, 1024)))
        p = math.pow(1024, i)
        s = round(size_bytes / p, 2)
        return f"{s} {size_name[i]}"

    def acquire_evidence(self, url_list):
        """
        步骤 1: 数据抓取与留存 (单视频全程录制版)
        """
        self.logger.info(f"开始执行取证任务，目标数量: {len(url_list)}")
        self.logger.info(f"证据存储路径: {self.base_dir}")

        with sync_playwright() as p:
            # 1. 启动浏览器 (headless=True 后台静默运行)
            browser = p.chromium.launch(headless=False)

            # 2. 设置 Context 并指定视频录制目录
            context = browser.new_context(
                viewport={'width': 1920, 'height': 1080},
                record_video_dir=self.video_dir,
                record_video_size={'width': 1920, 'height': 1080},
                ignore_https_errors=True
            )

            # 3. 开启唯一的页面 (开始录制)
            page = context.new_page()
            video_handle = page.video  # 获取视频句柄

            for i, url in enumerate(url_list, 1):
                print(f"[{i}/{len(url_list)}] 📸 Processing: {url}")
                try:
                    self.logger.info(f"正在访问: {url}")

                    try:
                        page.goto(url, timeout=40000, wait_until='networkidle')
                    except Exception:
                        self.logger.warning(f"Networkidle timeout, trying domcontentloaded: {url}")
                        page.goto(url, timeout=20000, wait_until='domcontentloaded')

                    # 强制等待 1 秒，确保视频录制到渲染画面
                    time.sleep(1)

                    # 生成文件名
                    safe_name = self._get_safe_filename(url)
                    timestamp_str = datetime.datetime.now().strftime("%H%M%S")
                    base_path = os.path.join(self.evidence_dir, f"{safe_name}_{timestamp_str}")

                    # 保存源码
                    with open(f"{base_path}.html", "w", encoding="utf-8") as f:
                        f.write(page.content())

                    # 截图
                    try:
                        page.screenshot(path=f"{base_path}.png", full_page=True)
                    except Exception as e:
                        self.logger.warning(f"全屏截图失败，尝试视口截图: {e}")
                        page.screenshot(path=f"{base_path}.png", full_page=False)

                    self.logger.info(f"SUCCESS | Saved: {safe_name}")

                except Exception as e:
                    self.logger.error(f"ERROR | URL: {url} | {str(e)}")

            # 4. 循环结束，关闭页面 (触发视频保存)
            video_path_temp = None
            if video_handle:
                video_path_temp = video_handle.path()

            page.close()
            context.close()
            browser.close()

            # 5. 重命名视频文件
            if video_path_temp and os.path.exists(video_path_temp):
                final_video_name = f"Full_Evidence_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.webm"
                final_video_path = os.path.join(self.video_dir, final_video_name)
                time.sleep(0.5)  # 等待文件释放
                try:
                    shutil.move(video_path_temp, final_video_path)
                    self.logger.info(f"🎥 完整录屏已保存: {final_video_path}")
                except Exception as e:
                    self.logger.error(f"视频重命名失败: {e}")

        self.logger.info("✅ 所有目标抓取完成。")

    def package_evidence(self):
        """步骤 2: 打包封存"""
        self.logger.info("开始打包固证文件...")
        self.zip_filename = f"{self.base_dir}.zip"

        try:
            with zipfile.ZipFile(self.zip_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
                for root, dirs, files in os.walk(self.base_dir):
                    for file in files:
                        if file.endswith(".zip") or file.endswith(".lock"):
                            continue
                        file_path = os.path.join(root, file)
                        arcname = os.path.relpath(file_path, start=os.path.dirname(self.base_dir))
                        zipf.write(file_path, arcname)

            self.logger.info(f"打包完成: {self.zip_filename}")
            return self.zip_filename
        except Exception as e:
            self.logger.error(f"打包失败: {str(e)}")
            return None

    def calculate_hashes(self, file_path):
        """步骤 3: 哈希计算"""
        if not file_path or not os.path.exists(file_path):
            return None

        self.logger.info("正在计算哈希值...")
        sha256_hash = hashlib.sha256()
        md5_hash = hashlib.md5()

        with open(file_path, "rb") as f:
            for byte_block in iter(lambda: f.read(4096), b""):
                sha256_hash.update(byte_block)
                md5_hash.update(byte_block)

        return {"md5": md5_hash.hexdigest(), "sha256": sha256_hash.hexdigest()}

    def generate_report(self, zip_path, hashes):
        """
        步骤 4: 生成专业级取证报告
        """
        if not zip_path or not hashes:
            return

        report_path = os.path.join(self.base_dir, "verification_report.txt")
        file_size_bytes = os.path.getsize(zip_path)
        file_size_human = self._format_size(file_size_bytes)
        hostname = socket.gethostname()
        os_info = f"{platform.system()} {platform.release()}"

        report_content = f"""
###############################################################################
#                                                                             #
#                   DIGITAL FORENSICS VERIFICATION REPORT                     #
#                          电子数据固证校验报告                               #
#                                                                             #
###############################################################################

[1] CASE INFORMATION / 案件信息
-------------------------------------------------------------------------------
Task Name       (任务名称) : {self.task_name}
Operator        (取证人员) : {self.operator}
Acquisition Time (固证时间) : {datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
Workstation     (工作站名) : {hostname}
OS Version      (操作系统) : {os_info}

[2] EVIDENCE DETAILS / 证据详情
-------------------------------------------------------------------------------
File Name       (文件名称) : {os.path.basename(zip_path)}
File Path       (存储路径) : {os.path.abspath(zip_path)}
File Size       (文件大小) : {file_size_human} ({file_size_bytes:,} bytes)
Total Targets   (目标数量) : {len(os.listdir(self.evidence_dir)) if os.path.exists(self.evidence_dir) else 'N/A'}

[3] INTEGRITY HASHES / 完整性校验值
-------------------------------------------------------------------------------
MD5    : {hashes['md5']}
SHA256 : {hashes['sha256']}

[4] STATEMENT / 声明
-------------------------------------------------------------------------------
This report certifies that the digital evidence listed above was acquired 
and preserved in a forensically sound manner. The hash values above can be 
used to verify that the data has not been altered since acquisition.

本报告证明上述电子证据已按照取证标准进行固定与封存。
上述哈希值可用于验证数据自获取以来是否未被篡改。

===============================================================================
                       GENERATED BY AUTOMATED FORENSICS TOOL
===============================================================================
"""
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(report_content.strip())

        self.logger.info(f"📄 专业版校验报告已生成: {report_path}")

    def run(self, urls):
        """执行流程"""
        # 1. 抓取
        self.acquire_evidence(urls)

        # 2. 打包 (注意: 自定义路径模式下通常不打包，或者包也放在自定义路径下)
        zip_path = self.package_evidence()

        # 3. 生成报告
        if zip_path:
            hashes = self.calculate_hashes(zip_path)
            self.generate_report(zip_path, hashes)


# --- 独立运行测试代码 ---
if __name__ == "__main__":
    test_urls = ["https://www.example.com"]
    collector = WebEvidenceCollector("Self_Test", operator="Tester")
    collector.run(test_urls)