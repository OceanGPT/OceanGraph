import argparse
from datetime import datetime
from pathlib import Path
import xarray as xr
import numpy as np
import os
import warnings

# 忽略 xarray 的时间解码警告
warnings.filterwarnings('ignore')

# ==========================================
# 1. 动态传参配置
# ==========================================
parser = argparse.ArgumentParser(description="Prepare XiHe model inputs from GLO12 and IFS NetCDF files")
parser.add_argument('--date', required=True, help="Initialization date in YYYYMMDD format")
parser.add_argument('--glo12_dir', required=True, help="Directory containing GLO12_YYYYMMDD.nc")
parser.add_argument('--ifs_dir', required=True, help="Directory containing IFS_YYYYMMDD.nc")
parser.add_argument(
    '--out_base_dir',
    type=Path,
    default=Path(__file__).resolve().parent / 'XiHe-GlobalOceanForecasting' / 'input_data',
    help="XiHe input_data directory, defaulting to the model checkout next to this script",
)
args = parser.parse_args()
DATE_STR = args.date
if len(DATE_STR) != 8 or not DATE_STR.isascii() or not DATE_STR.isdecimal():
    parser.error('--date must be a valid initialization date in YYYYMMDD format')
try:
    datetime.strptime(DATE_STR, '%Y%m%d')
except ValueError:
    parser.error('--date must be a valid initialization date in YYYYMMDD format')

GLORYS_FILE = os.path.join(args.glo12_dir, f'GLO12_{DATE_STR}.nc')
ERA5_FILE = os.path.join(args.ifs_dir, f'IFS_{DATE_STR}.nc')

OUTPUT_DEEP_DIR = os.path.join(args.out_base_dir, 'input_deep_data')
OUTPUT_SURFACE_DIR = os.path.join(args.out_base_dir, 'input_surface_data')
os.makedirs(OUTPUT_DEEP_DIR, exist_ok=True)
os.makedirs(OUTPUT_SURFACE_DIR, exist_ok=True)

OUT_DEEP_FILE = os.path.join(OUTPUT_DEEP_DIR, f'input_deep_{DATE_STR}.npy')
OUT_SURFACE_FILE = os.path.join(OUTPUT_SURFACE_DIR, f'input_surface_{DATE_STR}.npy')

print(f"🔍 正在加载 {DATE_STR} 的 NetCDF 数据...")
ds_ocean = xr.open_dataset(GLORYS_FILE)
ds_atmos = xr.open_dataset(ERA5_FILE)

# ==========================================
# 2. 空间与时间维度对齐 (增强兼容版)
# ==========================================
print("⚙️ 正在对齐网格与时间步...")

# 智能识别大气数据的时间维度 (兼容 time 和 time_counter)
atmos_time_dim = 'time_counter' if 'time_counter' in ds_atmos.dims else 'time'
atmos_step = ds_atmos.isel({atmos_time_dim: 0}) if atmos_time_dim in ds_atmos.dims else ds_atmos

u10_var = 'sowinu10' if 'sowinu10' in atmos_step.data_vars else 'u10'
v10_var = 'sowinv10' if 'sowinv10' in atmos_step.data_vars else 'v10'
atmos_step = atmos_step[[u10_var, v10_var]]
wind_lon = atmos_step.longitude.values.astype(np.float64)
wind_lat = atmos_step.latitude.values.astype(np.float64)
if wind_lon.ndim != 1 or wind_lon.size < 2 or not np.isfinite(wind_lon).all():
    raise ValueError('IFS requires a complete one-dimensional global longitude grid')
if (
    wind_lat.ndim != 1 or wind_lat.size < 2 or not np.isfinite(wind_lat).all()
    or np.unique(wind_lat).size != wind_lat.size
    or wind_lat.min() > float(ds_ocean.latitude.min())
    or wind_lat.max() < float(ds_ocean.latitude.max())
):
    raise ValueError('IFS latitude grid must cover the entire ocean grid')

# Normalize either global longitude convention and provide cyclic interpolation at the seam.
wrapped_lon = (wind_lon + 180.0) % 360.0 - 180.0
wind = atmos_step.assign_coords(longitude=wrapped_lon).sortby('longitude')
wind = wind.drop_duplicates('longitude')
longitude = wind.longitude.values
intervals = np.diff(np.r_[longitude, longitude[0] + 360.0])
if longitude.size < 2 or not np.allclose(intervals, np.median(intervals), rtol=1e-3, atol=1e-6):
    raise ValueError('IFS longitude grid must be regular and cover the full globe')
west = wind.isel(longitude=[-1]).assign_coords(longitude=[longitude[-1] - 360.0])
east = wind.isel(longitude=[0]).assign_coords(longitude=[longitude[0] + 360.0])
periodic_wind = xr.concat([west, wind, east], dim='longitude')
atmos_aligned = periodic_wind.interp(
    latitude=ds_ocean.latitude,
    longitude=ds_ocean.longitude,
    method='linear'
)

# 智能识别海洋数据的时间维度
ocean_time_dim = 'time_counter' if 'time_counter' in ds_ocean.dims else 'time'
ocean_step = ds_ocean.isel({ocean_time_dim: 0}) if ocean_time_dim in ds_ocean.dims else ds_ocean

# 提取并挤压多余维度
# XiHe channel labels 23..33 refer to the 23rd through 33rd GLO12 levels.
idx_1to22 = [0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 21]
idx_23to33 = list(range(22, 33))
expected_depths = np.array([
    0.4940, 2.6457, 5.0782, 7.9296, 11.4050, 15.8101, 21.5988, 29.4447,
    40.3441, 55.7643, 77.8539, 92.3261, 109.7293, 130.6660, 155.8507,
    186.1256, 222.4752, 266.0403, 318.1274, 380.2130, 453.9377, 541.0889, 643.5668,
])
source_depth = ocean_step['depth'].values
if (
    source_depth.ndim != 1 or source_depth.size <= idx_23to33[-1]
    or not np.allclose(source_depth[idx_1to22 + idx_23to33], expected_depths, rtol=0, atol=0.01)
):
    raise ValueError('GLO12 depth levels do not match the 23 XiHe model depths')

thetao = ocean_step['thetao'].squeeze().values
so = ocean_step['so'].squeeze().values
uo = ocean_step['uo'].squeeze().values
vo = ocean_step['vo'].squeeze().values
zos = ocean_step['zos'].squeeze().values

# 智能识别风速变量 (兼容 u10/v10 和 sowinu10/sowinv10)
u10 = atmos_aligned[u10_var].squeeze().values
v10 = atmos_aligned[v10_var].squeeze().values

# 处理可能存在的多时间步 (日均值)
if u10.ndim == 3:
    u10 = u10.mean(axis=0)
    v10 = v10.mean(axis=0)

if not np.isfinite(u10).all() or not np.isfinite(v10).all():
    raise ValueError('IFS winds are missing or non-finite on the ocean grid after interpolation')

# 提取 SST (以海水表面第0层位温代替)
sst = thetao[0, :, :]

# ==========================================
# 3. 严格按照 data.yaml 组装通道！
# ==========================================
print("🧱 正在按照 data.yaml 构建多通道张量...")

surface_list = [zos, u10, v10, sst]
for d in idx_1to22:
    surface_list.extend([thetao[d], so[d], uo[d], vo[d]])

deep_list = [zos, u10, v10, sst]
for d in idx_23to33:
    deep_list.extend([thetao[d], so[d], uo[d], vo[d]])

input_surface = np.stack(surface_list, axis=0)
input_deep = np.stack(deep_list, axis=0)

# ==========================================
# 4. 处理掩膜并添加 Batch 维度
# ==========================================
print("🎭 正在处理陆地掩膜并增加 Batch 维度...")
input_surface = np.nan_to_num(input_surface, nan=0.0)
input_deep = np.nan_to_num(input_deep, nan=0.0)

input_surface = np.expand_dims(input_surface, axis=0)
input_deep = np.expand_dims(input_deep, axis=0)

# ==========================================
# 5. 校验与保存
# ==========================================
print(f"📊 最终喂给模型的 Surface shape: {input_surface.shape}")
print(f"📊 最终喂给模型的 Deep shape: {input_deep.shape}")

np.save(OUT_SURFACE_FILE, input_surface.astype(np.float32))
np.save(OUT_DEEP_FILE, input_deep.astype(np.float32))

print("🎉 转换圆满完成！现在可以直接去跑 inference.py 了！")