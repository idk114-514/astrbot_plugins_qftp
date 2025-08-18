import os
import json
import uuid
import math
from pathlib import Path
from typing import Dict, List, Optional

# ----------------------------------------------------------------
# 1. 导入 AstrBot API
# ----------------------------------------------------------------
from astrbot.api import logger, AstrBotConfig
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
import astrbot.api.message_components as Comp

# 插件的数据文件（索引）将存储在这里
DATA_DIR = Path("data/file_manager")
INDEX_FILE = DATA_DIR / "index.json"

# ----------------------------------------------------------------
# 2. 注册插件
# ----------------------------------------------------------------
@register(
    "FileManager",
    "YourName",
    "一个智能文件管理插件",
    "1.0.5", # 版本号+1
    "your_repo_url"
)
class FileManagerPlugin(Star):
    # ----------------------------------------------------------------
    # 3. 初始化插件
    # ----------------------------------------------------------------
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.file_index: Dict[str, Dict] = {}
        logger.info("FileManager 插件开始初始化...")

        # 确保数据目录存在
        DATA_DIR.mkdir(parents=True, exist_ok=True)

        # 加载或创建初始索引
        if not self._load_index():
            self._build_index()

        logger.info(f"FileManager 插件初始化完成，索引了 {len(self.file_index)} 个文件。")

    # ----------------------------------------------------------------
    # 4. 核心功能：索引的加载、保存和构建
    # ----------------------------------------------------------------

    def _load_index(self) -> bool:
        """从文件加载索引"""
        if INDEX_FILE.exists():
            try:
                with open(INDEX_FILE, "r", encoding="utf-8") as f:
                    self.file_index = json.load(f)
                logger.info(f"成功从 {INDEX_FILE} 加载文件索引。")
                return True
            except (json.JSONDecodeError, IOError) as e:
                logger.error(f"加载索引文件失败: {e}")
                return False
        return False

    def _save_index(self):
        """将当前索引保存到文件"""
        try:
            with open(INDEX_FILE, "w", encoding="utf-8") as f:
                json.dump(self.file_index, f, ensure_ascii=False, indent=4)
            logger.info(f"文件索引已成功保存到 {INDEX_FILE}。")
        except IOError as e:
            logger.error(f"保存索引文件失败: {e}")

    def _build_index(self):
        """扫描主目录并构建新的索引"""
        main_dir = self.config.get("main_directory")
        if not main_dir or not os.path.isdir(main_dir):
            logger.error(f"配置的主目录 '{main_dir}' 不存在或不是一个目录。")
            self.file_index = {}
            return

        logger.info(f"开始扫描目录 '{main_dir}' 以构建文件索引...")
        new_index = {}
        for root, _, files in os.walk(main_dir):
            for filename in files:
                if filename == "index.json":
                    continue
                file_path = os.path.join(root, filename)
                file_id = str(uuid.uuid4().hex)[:8]
                relative_path = os.path.relpath(file_path, main_dir)
                
                scope = os.path.dirname(relative_path)
                if not scope or scope == '.':
                    scope = '/'

                new_index[file_id] = {
                    "name": filename,
                    "path": file_path,
                    "scope": scope
                }
        self.file_index = new_index
        self._save_index()
        logger.info(f"索引构建完成，共找到 {len(self.file_index)} 个文件。")

    # ----------------------------------------------------------------
    # 5. 命令实现
    # ----------------------------------------------------------------

    @filter.command_group("fm", alias={'fs', 'file', '文件管理'})
    def file_manager_group(self):
        """文件管理命令组"""
        pass

    @file_manager_group.command("刷新", alias={'refresh'})
    async def refresh_index(self, event: AstrMessageEvent):
        """文件刷新的语法是：文件刷新"""
        logger.info(f"用户 {event.get_sender_id()} 请求刷新文件索引。")
        self._build_index()
        yield event.plain_result(f"文件索引已刷新，当前共索引 {len(self.file_index)} 个文件。")

    @file_manager_group.command("搜索", alias={'search'})
    async def search_files(self, event: AstrMessageEvent, 名称: str, 范围: Optional[str] = None):
        """文件搜索的格式是：文件搜索 名称 [范围]"""
        logger.info(f"用户 {event.get_sender_id()} 搜索: 名称='{名称}', 范围='{范围}'")
        
        results = []
        for file_id, info in self.file_index.items():
            scope_match = True
            if 范围 and info.get("scope") != 范围:
                scope_match = False
            
            name_match = 名称.lower() in info["name"].lower()
            
            if scope_match and name_match:
                # [修改] 将范围也添加到结果中
                results.append((file_id, info["name"], info["scope"]))
        
        if not results:
            yield event.plain_result(f"未找到名称包含 '{名称}' 的文件。")
            return

        # [修改] 格式化输出，加入范围信息
        result_lines = []
        for file_id, file_name, file_scope in results:
            scope_text = f" | 范围: {file_scope}" if file_scope != '/' else ""
            result_lines.append(f"ID: {file_id} | 名称: {file_name}{scope_text}")

        result_text = f"为你找到 {len(results)} 个相关文件：\n" + "\n".join(result_lines)
        
        if len(results) < 10:
            yield event.plain_result(result_text)
        else:
            node = Comp.Node(
                uin=event.get_self_id(),
                name="搜索结果",
                content=[Comp.Plain(result_text)]
            )
            yield event.chain_result([node])
            
        logger.info(f"已向用户 {event.get_sender_id()} 发送 {len(results)} 条搜索结果。")

    @file_manager_group.command("列表", alias={'list'})
    async def list_files(self, event: AstrMessageEvent):
        """文件列表是：分页数返回index的内容，可指定范围"""
        parts = event.message_str.strip().split()
        subcommand_pos = -1
        for i, part in enumerate(parts):
            if part in ['列表', 'list']:
                subcommand_pos = i
                break
        
        args = parts[subcommand_pos + 1:] if subcommand_pos != -1 else []
        
        page = 1
        scope = None
        for arg in args:
            if arg.isdigit():
                page = int(arg)
            else:
                scope = arg

        logger.info(f"用户 {event.get_sender_id()} 请求文件列表: 页码={page}, 范围='{scope}'")
        
        items_per_page = 10
        if not self.file_index:
            yield event.plain_result("文件索引为空，请先使用 '文件刷新' 命令。")
            return

        if scope:
            all_items = [(fid, info) for fid, info in self.file_index.items() if info.get('scope') == scope]
            if not all_items:
                yield event.plain_result(f"范围 '{scope}' 内没有找到任何文件。")
                return
        else:
            all_items = list(self.file_index.items())

        total_pages = math.ceil(len(all_items) / items_per_page)

        if not (1 <= page <= total_pages):
            yield event.plain_result(f"页码无效。总共有 {total_pages} 页。")
            return

        start_index = (page - 1) * items_per_page
        end_index = start_index + items_per_page
        page_items = all_items[start_index:end_index]

        title = f"文件列表 (第 {page}/{total_pages} 页)"
        if scope:
            title = f"文件列表 (范围: {scope}, 第 {page}/{total_pages} 页)"
        
        list_text = f"{title}\n\n"
        for file_id, info in page_items:
            list_text += f"ID: {file_id}\n名称: {info['name']}\n"
            if info.get('scope') and info['scope'] != '/':
                list_text += f"范围: {info['scope']}\n"
            list_text += "\n"
        
        node = Comp.Node(
            uin=event.get_self_id(),
            name="文件列表",
            content=[Comp.Plain(list_text.strip())]
        )
        yield event.chain_result([node])
        logger.info(f"已向用户 {event.get_sender_id()} 发送文件列表。")

    @file_manager_group.command("下载", alias={'download'})
    async def download_files(self, event: AstrMessageEvent):
        """文件下载的语法是：文件下载 id1 [id2] [id3] ..."""
        parts = event.message_str.strip().split()
        subcommand_pos = -1
        for i, part in enumerate(parts):
            if part in ['下载', 'download']:
                subcommand_pos = i
                break
        
        ids = parts[subcommand_pos + 1:] if subcommand_pos != -1 else []

        if not ids:
            yield event.plain_result("用法: /fm 下载 id1 [id2] ...")
            return
        
        logger.info(f"用户 {event.get_sender_id()} 请求下载文件ID: {ids}")

        for file_id in ids:
            file_id = file_id.strip()
            info = self.file_index.get(file_id)
            if not info:
                await event.send(event.plain_result(f"未找到ID为 '{file_id}' 的文件。"))
                continue
            
            file_path = info["path"]
            if not os.path.exists(file_path):
                await event.send(event.plain_result(f"文件 '{info['name']}' (ID: {file_id}) 在磁盘上不存在，建议刷新索引。"))
                continue

            try:
                file_size = os.path.getsize(file_path) / 1024 / 1024 # MB
                message_chain = [
                    Comp.Plain(f"为你发送文件：\n名称: {info['name']}\nID: {file_id}\n大小: {file_size:.2f} MB"),
                    Comp.File(file=file_path, name=info['name'])
                ]
                await event.send(event.chain_result(message_chain))
                logger.info(f"已向用户 {event.get_sender_id()} 发送文件: {info['name']}")
            except Exception as e:
                logger.error(f"发送文件 {file_id} 失败: {e}")
                await event.send(event.plain_result(f"发送文件 '{info['name']}' (ID: {file_id}) 失败。"))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @file_manager_group.command("删除", alias={'delete', 'del'})
    async def delete_files(self, event: AstrMessageEvent):
        """文件删除的语法是：文件删除 id1 [id2] [id3] ..."""
        parts = event.message_str.strip().split()
        subcommand_pos = -1
        for i, part in enumerate(parts):
            if part in ['删除', 'delete', 'del']:
                subcommand_pos = i
                break

        ids_to_delete = parts[subcommand_pos + 1:] if subcommand_pos != -1 else []

        if not ids_to_delete:
            yield event.plain_result("用法: /fm 删除 id1 [id2] ...")
            return

        logger.info(f"管理员 {event.get_sender_id()} 请求删除文件ID: {ids_to_delete}")
        deleted_count = 0
        errors = []
        for file_id in ids_to_delete:
            file_id = file_id.strip()
            if file_id in self.file_index:
                info = self.file_index[file_id]
                try:
                    os.remove(info["path"])
                    del self.file_index[file_id]
                    deleted_count += 1
                    logger.info(f"文件 {info['path']} 已被删除。")
                except OSError as e:
                    errors.append(f"删除文件 '{info['name']}' (ID: {file_id}) 失败: {e}")
                    logger.error(f"删除文件 {info['path']} 失败: {e}")
            else:
                errors.append(f"未找到ID为 '{file_id}' 的文件。")

        self._save_index()
        response = f"成功删除 {deleted_count} 个文件。"
        if errors:
            response += "\n发生以下错误：\n" + "\n".join(errors)
        yield event.plain_result(response)

    @filter.permission_type(filter.PermissionType.ADMIN)
    @file_manager_group.command("重命名", alias={'rename'})
    async def rename_file(self, event: AstrMessageEvent, file_id: str, new_name: str):
        """文件重命名的语法是：文件重命名 id name"""
        logger.info(f"管理员 {event.get_sender_id()} 请求重命名文件 {file_id} 为 '{new_name}'")
        if file_id not in self.file_index:
            yield event.plain_result(f"未找到ID为 '{file_id}' 的文件。")
            return

        info = self.file_index[file_id]
        old_path = info["path"]
        dir_name = os.path.dirname(old_path)
        new_path = os.path.join(dir_name, new_name)

        try:
            os.rename(old_path, new_path)
            info["name"] = new_name
            info["path"] = new_path
            self._save_index()
            yield event.plain_result(f"文件已成功重命名为 '{new_name}'。")
            logger.info(f"文件 {old_path} 已重命名为 {new_path}")
        except OSError as e:
            yield event.plain_result(f"重命名失败: {e}")
            logger.error(f"重命名文件 {old_path} 失败: {e}")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @file_manager_group.command("移动", alias={'move', 'mv'})
    async def move_file(self, event: AstrMessageEvent, file_id: str, path: str):
        """移动文件的语法是：移动文件 id path"""
        logger.info(f"管理员 {event.get_sender_id()} 请求移动文件 {file_id} 到 '{path}'")
        if file_id not in self.file_index:
            yield event.plain_result(f"未找到ID为 '{file_id}' 的文件。")
            return

        info = self.file_index[file_id]
        main_dir = self.config.get("main_directory")
        
        dest_path_abs = os.path.abspath(os.path.join(main_dir, path.strip("/\\")))
        
        if not dest_path_abs.startswith(os.path.abspath(main_dir)):
            yield event.plain_result("错误：目标路径超出主目录范围。")
            return

        new_path = os.path.join(dest_path_abs, info["name"])

        try:
            os.makedirs(os.path.dirname(new_path), exist_ok=True)
            os.rename(info["path"], new_path)
            
            info["path"] = new_path
            info["scope"] = os.path.relpath(os.path.dirname(new_path), main_dir)
            if info["scope"] == ".": info["scope"] = "/"
            self._save_index()
            
            yield event.plain_result(f"文件已成功移动到 '{path}'。")
            logger.info(f"文件 {info['path']} 已移动到 {new_path}")
        except OSError as e:
            yield event.plain_result(f"移动文件失败: {e}")
            logger.error(f"移动文件 {info['path']} 失败: {e}")