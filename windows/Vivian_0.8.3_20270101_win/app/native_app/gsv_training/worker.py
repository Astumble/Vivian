"""Run in the GPT-SoVITS interpreter, never in the desktop app process."""

import gc
import json
import mmap
import os
from pathlib import Path
import random
import runpy
import struct
import sys
import time


def decoder_path(filename: str) -> str:
    """Use extended Windows paths for long inputs to the bundled FFmpeg."""
    if os.name != "nt" or filename.startswith("\\\\?\\"):
        return filename
    path = os.path.abspath(filename)
    if len(path.encode("utf-16-le")) < 520:
        return filename
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def isolate_audio_cache(directory: Path) -> None:
    # pooch resolves librosa's default cache even when LIBROSA_DATA_DIR is set.
    # This standalone worker can run with no Windows shell profile.
    try:
        import appdirs
    except ModuleNotFoundError:
        return
    original = appdirs.user_cache_dir

    def cache(appname=None, *args, **kwargs):
        if appname == "librosa":
            return str(directory / "cache" / "librosa")
        return original(appname, *args, **kwargs)

    appdirs.user_cache_dir = cache


def configure_decoder() -> None:
    # Keep the distribution's PCM conversion and scope this adapter to this worker.
    from tools import my_utils

    original = my_utils.load_audio

    def decode(filename, rate):
        return original(decoder_path(os.fspath(filename)), rate)

    my_utils.load_audio = decode


def offline(event, args):
    """Keep preprocessing offline. A missing dependency must not trigger a download."""
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise PermissionError("训练仅可使用本地模型")
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        paths = args[:1]
    elif event in ("os.remove", "os.rmdir", "os.rename", "os.mkdir", "os.symlink", "os.link"):
        paths = args[:2] if event in ("os.rename", "os.symlink", "os.link") else args[:1]
    else:
        return
    for path in paths:
        if isinstance(path, (bytes, str)):
            dst = Path(os.path.abspath(os.fsdecode(path)))
            if dst == home or home in dst.parents:
                raise PermissionError("GPT-SoVITS 安装目录只读")


def localize():
    # The distribution uses relpath(__file__) on import, which breaks if a
    # workspace is on a different drive from the offline model installation.
    try:
        if home.drive.lower() != job.drive.lower():
            here = Path(__file__).resolve().parent
            os.chdir(here if here.drive.lower() == home.drive.lower() else home)
        from tools.i18n import i18n

        i18n.I18N_JSON_DIR = str(home / "tools/i18n/locale")
    finally:
        os.chdir(job)


def ready():
    while (job / "pause").exists():
        time.sleep(0.15)


def emit(message, fraction, **fields):
    ready()
    record = dict(stage=stage, progress=round(fraction, 5), message=message, **fields)
    with (job / (stage + ".jsonl")).open("a", encoding="utf8") as log:
        log.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")


def prepare():
    """Use the distribution's v2 text, HuBERT and semantic extractors on a private copy."""
    emit("开始提取文本和音频特征", 0.025)
    source = job / "labels.list"
    os.environ.update(
        inp_text=str(source),
        inp_wav_dir=str(job / "wav"),
        opt_dir=str(job),
        exp_name="voice",
        i_part="0",
        all_parts="1",
        is_half="False",
        bert_pretrained_dir=base["bert"],
        bert_path=base["bert"],
        cnhubert_base_dir=base["hubert"],
        pretrained_s2G=base["s2"],
        s2config_path=str(gsv / "configs/s2.json"),
    )
    # Resolve upstream's relative G2PW path without changing cwd to the installation.
    if "|zh|" in source.read_text(encoding="utf8"):
        import text.g2pw as engine

        original = engine.G2PWPinyin

        def absolute_pinyin(**kwargs):
            kwargs["model_dir"] = str(gsv / "text/G2PWModel")
            return original(**kwargs)

        engine.G2PWPinyin = absolute_pinyin
        try:
            from text import chinese2  # noqa: F401 - initialize the upstream module with the local dictionary
        finally:
            engine.G2PWPinyin = original
    expected = {line.split("|")[0] for line in source.read_text(encoding="utf8").splitlines()}
    for offset, (script, message) in enumerate(
        (
            ("1-get-text.py", "文本与读音对齐"),
            ("2-get-hubert-wav32k.py", "提取声音特征"),
            ("3-get-semantic.py", "提取语义序列"),
        )
    ):
        emit(message, 0.05 + 0.08 * offset)
        runpy.run_path(str(gsv / "prepare_datasets" / script), run_name="__main__")
        gc.collect()
        if offset == 1:
            if not all(
                (job / "4-cnhubert" / (name + ".pt")).is_file()
                and (job / "5-wav32k" / name).is_file()
                for name in expected
            ):
                raise RuntimeError("音频特征缺失，请检查录音")
            continue
        filename, header = (
            ("2-name2text-0.txt", "")
            if not offset
            else ("6-name2semantic-0.tsv", "item_name\tsemantic_audio\n")
        )
        lines = (job / filename).read_text(encoding="utf8").strip().splitlines()
        if {line.split("\t")[0] for line in lines} != expected or any(
            len(line.split("\t")) < 2 or not line.split("\t")[1].strip() for line in lines
        ):
            raise RuntimeError("部分素材特征无效，请检查语言和转录")
        target = job / filename.replace("-0.", ".")
        target.write_text(header + "\n".join(lines) + "\n", encoding="utf8")
    emit("预处理完成", 0.26, clips=len(expected))


def batches(data, names, collate, epoch):
    # The upstream small-data loaders pad to ~100 items by replication.
    # Keep one occurrence per approved clip per epoch for CPU jobs.
    by_name = {name: i for i, name in enumerate(names)}
    if not by_name or len(by_name) != options["count"]:
        raise ValueError("部分素材未通过模型的时长或语速检查，请检查录音与标注")
    indices = [by_name[key] for key in sorted(by_name)]
    random.Random(145 + epoch).shuffle(indices)
    width = options["batch"]
    for pos in range(0, len(indices), width):
        ready()
        group = [data[i] for i in indices[pos : pos + width]]
        yield collate(group), min(1.0, (pos + width) / len(indices)), len(indices)


def _publish_gradient(step, norm):
    # No extra pass over parameters. Keep this scalar out of emit() and its JSONL file.
    tag = os.environ.get("VIVIAN_GRAD_LINK")
    if not tag:
        return
    try:
        with mmap.mmap(-1, 64 * 24, tagname=tag) as link:
            offset = (step % 64) * 24
            link[offset:offset + 24] = struct.pack("<QdQ", step, float(norm), step)
    except Exception:
        pass


def update(optimizer, objective):
    import torch

    if not torch.isfinite(objective):
        raise ArithmeticError("训练损失异常")
    optimizer.zero_grad(set_to_none=True)
    objective.backward()
    parameters = [
        p for group in optimizer.param_groups for p in group["params"] if p.grad is not None
    ]
    norm = torch.nn.utils.clip_grad_norm_(parameters, 10.0, error_if_nonfinite=True)
    optimizer.step()
    return norm


def publish(model, initial, config, name, steps):
    """Only export the inference weights. Verify a real change after FP16 round-trip."""
    import torch

    state = {}
    changes = 0
    for key, value in model.state_dict().items():
        if "enc_q" in key:
            continue
        v = value.detach().cpu().half()
        if not torch.isfinite(v).all():
            raise ArithmeticError("权重超出导出精度范围")
        if key in initial and v.is_floating_point():
            changes += int(torch.count_nonzero(v != initial[key].half()))
        state[key] = v
    if not changes:
        raise RuntimeError("模型没有可验证的权重变化")
    ready()
    target = job / name
    info = f"Vivian CPU v2 {stage} / {steps} steps"
    torch.save(dict(weight=state, config=config, info=info), target.with_suffix(".part"))
    target.with_suffix(".part").replace(target)
    emit(
        "已验证导出权重有变化",
        0.68 if stage == "sovits" else 0.995,
        changed_values=changes,
        steps=steps,
    )


def fit_sovits():
    """Single-process CPU fine-tuning with the installed V2 acoustic model and losses."""
    emit("加载 SoVITS V2", 0.27)
    import torch
    from module.models import MultiPeriodDiscriminator, SynthesizerTrn
    from module.data_utils import TextAudioSpeakerLoader, TextAudioSpeakerCollate
    from module.mel_processing import mel_spectrogram_torch, spec_to_mel_torch
    from module.losses import generator_loss, discriminator_loss, feature_loss, kl_loss
    from module.commons import slice_segments
    from types import SimpleNamespace

    cfg = json.loads((gsv / "configs/s2.json").read_text(encoding="utf8"))
    cfg["model"]["version"] = cfg["version"] = "v2"
    cfg["train"].update(fp16_run=False, batch_size=options["batch"], epochs=options["sovits"])
    spec = SimpleNamespace(**cfg["data"], exp_dir=str(job))
    training = SimpleNamespace(**cfg["train"])
    data = TextAudioSpeakerLoader(spec)
    names = [item[0] for item in data.audiopaths_sid_text]
    collate = TextAudioSpeakerCollate()
    frames = training.segment_size // spec.hop_length
    generator = SynthesizerTrn(
        spec.filter_length // 2 + 1, frames, n_speakers=spec.n_speakers, **cfg["model"]
    )
    discriminator = MultiPeriodDiscriminator(cfg["model"]["use_spectral_norm"])
    initial = torch.load(base["s2"], map_location="cpu")["weight"]
    missing, unknown = generator.load_state_dict(initial, strict=False)
    if unknown or any(not k.startswith("enc_q.") for k in missing):
        raise ValueError("SoVITS 预训练模型与配置不匹配")
    discriminator.load_state_dict(torch.load(base["disc"], map_location="cpu")["weight"])
    generator.train()
    discriminator.train()

    def optim(params):
        return torch.optim.AdamW(
            params, lr=training.learning_rate, betas=training.betas, eps=training.eps
        )

    lower = ("enc_p.text_embedding.", "enc_p.encoder_text.", "enc_p.mrte.")
    slow, main = [], []
    for key, p in generator.named_parameters():
        if p.requires_grad:
            (slow if key.startswith(lower) else main).append(p)
    opt_g = optim(
        [
            dict(params=main),
            dict(params=slow, lr=training.learning_rate * training.text_low_lr_rate),
        ]
    )
    opt_d = optim(discriminator.parameters())
    common = (spec.filter_length, spec.n_mel_channels, spec.sampling_rate)
    mel_limits = (spec.mel_fmin, spec.mel_fmax)
    steps = 0
    for epoch in range(1, training.epochs + 1):
        for batch, part, count in batches(data, names, collate, epoch):
            ssl, _, spectrum, lengths, audio, _, phones, phone_lengths = batch
            if torch.any(audio.abs().amax(dim=(1, 2)) < 1e-5):
                raise ValueError("空白音频或解码失败")
            predicted, ssl_cost, starts, _, mask, hidden, _ = generator(
                ssl, spectrum, lengths, phones, phone_lengths
            )
            mel = spec_to_mel_torch(spectrum, *common, *mel_limits)
            truth = slice_segments(mel, starts, frames)
            generated = mel_spectrogram_torch(
                predicted.squeeze(1), *common, spec.hop_length, spec.win_length, *mel_limits
            )
            segment = slice_segments(audio, starts * spec.hop_length, training.segment_size)
            valid, fake, _, _ = discriminator(segment, predicted.detach())
            disc_cost = discriminator_loss(valid, fake)[0]
            update(opt_d, disc_cost)
            discriminator.requires_grad_(False)
            _, fake, real_maps, fake_maps = discriminator(segment, predicted)
            _, z_p, m_p, logs_p, _, logs_q = hidden
            objective = (
                torch.nn.functional.l1_loss(generated, truth) * training.c_mel
                + kl_loss(z_p, logs_q, m_p, logs_p, mask) * training.c_kl
                + feature_loss(real_maps, fake_maps)
                + generator_loss(fake)[0]
                + ssl_cost
            )
            norm = update(opt_g, objective)
            discriminator.requires_grad_(True)
            steps += 1
            _publish_gradient(steps, norm)
            emit(
                f"SoVITS 第 {epoch}/{training.epochs} 轮",
                0.28 + 0.39 * (epoch - 1 + part) / training.epochs,
                epoch=epoch,
                step=steps,
                loss=objective.item(),
                discriminator=disc_cost.item(),
                clips=count,
            )
    publish(generator, initial, cfg, "voice.pth", steps)


def fit_gpt():
    """V2 text-to-semantics fine-tuning, one real update per CPU batch."""
    emit("加载 GPT 声学语义模型", 0.69)
    import torch
    import yaml
    from AR.data.dataset import Text2SemanticDataset
    from AR.models.t2s_lightning_module import Text2SemanticLightningModule

    cfg = yaml.safe_load((gsv / "configs/s1longer-v2.yaml").read_text(encoding="utf8"))
    cfg["train"].update(precision="32", epochs=options["gpt"], batch_size=options["batch"])
    data = Text2SemanticDataset(
        str(job / "2-name2text.txt"),
        str(job / "6-name2semantic.tsv"),
        max_sec=cfg["data"]["max_sec"],
    )
    net = Text2SemanticLightningModule(cfg, job, is_train=False)
    initial = torch.load(base["s1"], map_location="cpu")["weight"]
    net.load_state_dict(initial)
    net.train()
    optimizer = torch.optim.AdamW(
        net.parameters(), lr=cfg["optimizer"]["lr_init"], weight_decay=0.0
    )
    steps = 0
    for epoch in range(1, options["gpt"] + 1):
        for batch, part, count in batches(data, data.item_names, data.collate, epoch):
            objective, accuracy = net.model.forward_old(
                batch["phoneme_ids"],
                batch["phoneme_ids_len"],
                batch["semantic_ids"],
                batch["semantic_ids_len"],
                batch["bert_feature"],
            )
            objective = objective / batch["semantic_ids_len"].sum()
            norm = update(optimizer, objective)
            steps += 1
            _publish_gradient(steps, norm)
            emit(
                f"GPT 第 {epoch}/{options['gpt']} 轮",
                0.7 + 0.28 * (epoch - 1 + part) / options["gpt"],
                epoch=epoch,
                step=steps,
                loss=objective.item(),
                accuracy=float(accuracy),
                clips=count,
            )
    publish(net, initial, cfg, "voice.ckpt", steps)


if __name__ == "__main__":
    home, job = map(Path, sys.argv[1:3])
    stage = sys.argv[3]
    gsv = home / "GPT_SoVITS"
    sys.path[:0] = [str(gsv), str(home)]
    sys.addaudithook(offline)
    os.environ.update(
        version="v2",
        hz="25hz",
        GRADIO_ANALYTICS_ENABLED="False",
        GRADIO_TEMP_DIR=str(job / "gradio"),
        DO_NOT_TRACK="1",
    )
    options = json.loads((job / "settings.json").read_text(encoding="utf8"))
    base = options["base"]
    isolate_audio_cache(job)
    localize()
    if stage in ("prepare", "sovits"):
        configure_decoder()
    random.seed(145)
    if stage == "prepare":
        prepare()
    else:
        import numpy as np
        import torch

        np.random.seed(145)
        torch.manual_seed(145)
        torch.set_num_threads(int(os.environ["OMP_NUM_THREADS"]))
        (fit_sovits if stage == "sovits" else fit_gpt)()
