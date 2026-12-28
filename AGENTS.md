# OAS 项目规则

## 首次配置（Windows）
- 在 Backend 根目录用已安装 `requirements.txt` 依赖的 Python 3.10 运行 `python share_setup.py --init --name oas1`。需要其他配置时替换 `--name` 的值后重新运行。命令生成 `config/template.json`、`config/<配置名>.json` 和 `config/deploy.yaml`，默认禁用所有任务，保留已有文件，无需连接设备。
- 在 `config/deploy.yaml` 填本机实际的 `PythonExecutable`、`GitExecutable`、`AdbExecutable` 路径。新克隆不包含 `toolkit/`，不要沿用不存在的路径。核对仓库和分支，按 [README 的首次运行说明](README.md#本地私人配置与首次运行) 保持自动更新、自动连接、替换 ADB 和自动重启关闭。
- 在 `config/<配置名>.json` 的 `script.device` 填本机核实过的 ADB 序列号 `serial`、窗口标题 `handle`、游戏包名 `package_name`、`screenshot_method` 和 `control_method`。涉及模拟器实例名或安装路径时也用本机值。多账号任务按需填写自己的角色、区服、账号和参与者。`config/local_values.json`、通知凭证和私人识别模板按 README 在本地准备，勿提交。
- 从 Backend 根目录运行下面的命令。把末尾的 `oas1` 换成实际配置名。它先检查文件是否存在，再通过 OAS 加载配置，成功会打印配置名。此检查不联网、不启动设备。

```powershell
python -c "import sys; from pathlib import Path; from module.config.config import Config; name=sys.argv[1]; Path('config', name + '.json').stat(); print(Config(config_name=name).model.config_name)" oas1
```

## 提交与推送
- 每次完成代码修改后，运行相关回归测试并检查 `git diff --check`，及时创建 Git 提交，不留到下一轮。
- 按任务范围暂存文件；不混入无关改动、日志、运行配置、凭证、私有截图或本机第三方二进制。
- 每天北京时间 22:00 将已提交代码推送到当前分支配置的远端上游；用户明确要求立即推送时例外。
- 推送后核对远端提交；失败时保留本地提交并报告原因，不强制推送，不重写历史。
- 上述时间是项目约定；自动执行需有单独的定时任务，不能仅凭本文件声称已配置自动推送。

## 验证
- 在 Backend 根目录使用 `toolkit/python.exe -m unittest dev_tools.<测试模块> -q` 运行相关离线测试。
- 运行配置与设备安全约束见 `README.md`；修复与测试不得无故启动、关闭或重启模拟器，也不得切换桌面。
