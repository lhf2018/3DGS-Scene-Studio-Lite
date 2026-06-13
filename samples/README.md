内置样例配置目录。图片仍在 `G:\测试中\` 或用户自选路径；此处只放**匹配规则**和**相机参数**。

## chair_closeup

- `profile.json`：100 张、`frame_00001` … `frame_00100`
- `transforms.json`：合成椅子多视角相机位姿

用户上传上述 100 张 JPG 时，服务会自动复制 `transforms.json` 到任务目录，无需手动选择该文件。

更新样例图后请运行：

```powershell
.\.venv\Scripts\python.exe scripts\generate_chair_sample_images.py
```

会同步更新本目录下的 `transforms.json`。
