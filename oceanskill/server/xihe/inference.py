import os
import onnxruntime
import numpy as np
import argparse
import pathlib
import xarray as xr
import pandas as pd
from data_process import process_data
import torch
from datetime import datetime, timedelta
import re

file_path = os.path.dirname(os.path.abspath(__file__))
project_path = os.path.dirname(file_path)

class inference_onnx():
    def __init__(self, onnx_file_path, yaml_path, origin_input, input, output):
        super().__init__()
        self.onnx_file_path = onnx_file_path
        self.yaml_path = yaml_path
        # 初始化数据处理
        self.data_processing = process_data(yaml_path, origin_input, input, output)
        self.out_transforms = self.data_processing.get_denormalize()
        
        # --- 核心修改：强制使用 CPU 并在初始化时加载模型 ---
        print(f"正在加载模型至 CPU (请稍候...): {os.path.basename(onnx_file_path)}")
        
        # Disable the CPU arena to limit retained activation allocations.
        sess_options = onnxruntime.SessionOptions()
        sess_options.enable_cpu_mem_arena = False
        sess_options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_ENABLE_ALL
        
        # 显式指定 CPU 提供者，不检测 CUDA
        providers = ['CPUExecutionProvider']
        
        # 在初始化时就建立 session，避免每次 inference 重复加载导致内存堆积
        self.ort_session = onnxruntime.InferenceSession(
            self.onnx_file_path, 
            sess_options=sess_options, 
            providers=providers
        )

    def inference(self, input_path):
        # Load here so replacing x releases the raw tensor before ONNX runs.
        x = torch.from_numpy(np.load(input_path).astype(np.float32, copy=False))
        x = self.data_processing.read_data(x)
        
        # 准备输入字典
        input_name = self.ort_session.get_inputs()[0].name
        ort_inputs = {input_name: x}
        
        # 执行推理
        print(f"开始 CPU 推理计算...")
        ort_output = self.ort_session.run(None, ort_inputs)[0]
        
        # 后处理
        output = self.out_transforms(torch.from_numpy(ort_output))
        return output

def extract_date_from_filename(filename):
    """Extract date from filename like input_surface_20190101.npy"""
    match = re.search(r'(\d{8})', os.path.basename(filename))
    if match:
        return match.group(1)
    raise ValueError(f"Cannot extract date from filename: {filename}")

def npy2nc(npy_data, init_date_str, lead_day, save_path):
    """
    Convert numpy format into nc file
    
    Args:
        npy_data: numpy array with forecast data
        init_date_str: initial date in YYYYMMDD format
        lead_day: forecast lead time in days
        save_path: output directory
    """
    # latitude & longitude
    lat_path = os.path.join(file_path, 'mercator_lat.npy')
    lon_path = os.path.join(file_path, 'mercator_lon.npy')
    lat, lon = np.load(lat_path), np.load(lon_path)

    # depth
    depth = np.array(
        [0.4940, 2.6457, 5.0782, 7.9296, 11.4050, 15.8101, 21.5988, 29.4447, 40.3441, 55.7643, 77.8539, 92.3261, 109.7293,
         130.6660, 155.8507, 186.1256, 222.4752, 266.0403, 318.1274, 380.2130, 453.9377, 541.0889, 643.5668])

    variables = ['thetao', 'so', 'uo', 'vo', 'zos', 'sst']
    units = ['degrees_C', '1e-3', 'm s-1', 'm s-1', 'm', 'degrees_C']
    layer_index = [
                       [2, 6, 10, 14, 18, 22, 26, 30, 34, 38, 42, 46, 50, 54, 58, 62, 66, 70, 74, 78, 82, 86, 90],
                       [3, 7, 11, 15, 19, 23, 27, 31, 35, 39, 43, 47, 51, 55, 59, 63, 67, 71, 75, 79, 83, 87, 91],
                       [4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 60, 64, 68, 72, 76, 80, 84, 88, 92],
                       [5, 9, 13, 17, 21, 25, 29, 33, 37, 41, 45, 49, 53, 57, 61, 65, 69, 73, 77, 81, 85, 89, 93],
                       0,
                       1
                  ]
    
    # Calculate forecast date
    init_date = datetime.strptime(init_date_str, '%Y%m%d')
    fcst_date = init_date + timedelta(days=lead_day)
    fcst_date_str = fcst_date.strftime('%Y%m%d')
    
    print(f"  Forecast: {init_date_str} + {lead_day} days = {fcst_date_str}")
    
    for i in range(len(variables)):
        # New filename format: {init_date}_lead{N}d_{fcst_date}_{variable}.nc
        nc_file_path = os.path.join(save_path, f"{init_date_str}_lead{lead_day}d_{fcst_date_str}_{variables[i]}.nc")
        coords_dict = {
            'time': pd.date_range(fcst_date_str[0:4] + "-" + fcst_date_str[4:6] + "-" + fcst_date_str[6:] + " 00:00:00", periods=1),
            'latitude':lat.astype(np.float32),
            'longitude':lon.astype(np.float32)
        }
        dims = ['time','latitude','longitude']
        if i < 4:
            dims = ['time', 'depth','latitude','longitude']
            coords_dict['depth']=depth.astype(np.float32)

        nc_dataset = xr.DataArray(npy_data[:,layer_index[i], :, :].astype(np.float32), dims=dims, coords=coords_dict).to_dataset(name=variables[i])
        nc_dataset[variables[i]].attrs['units'] = units[i]
        nc_dataset.to_netcdf(nc_file_path)    
            
if __name__ == "__main__":
    input_path = os.path.join(project_path,'input_data')
    output_path = os.path.join(project_path,'output_data')
    parser = argparse.ArgumentParser(description='inference program of xihe')
    parser.add_argument('--input_path', type=str, default=input_path, help='input data path:{0}'.format(input_path))
    parser.add_argument('--lead_day', type=int, default=7, help='lead time')
    parser.add_argument('--save_path', type=str, default=output_path, help='output data path:{0}'.format(output_path))
    # --- 新增：允许指定预测日期 ---
    parser.add_argument('--date', type=str, default=None, help='initialization date in YYYYMMDD format (e.g., 20240103)')
    args = parser.parse_args()

    # --- 核心修改：明确日期选取逻辑 ---
    if args.date:
        # 如果命令行指定了日期，就精确使用该日期
        datatime_str = args.date
        print(f"Using explicitly provided date: {datatime_str}")
        
        # 校验指定日期的文件是否存在
        check_surface_file = os.path.join(args.input_path, 'input_surface_data', f'input_surface_{datatime_str}.npy')
        if not os.path.exists(check_surface_file):
            raise FileNotFoundError(f"Missing input file for the specified date {datatime_str}: {check_surface_file}")
    else:
        # 如果没有指定日期，自动检测最新的文件
        surface_files = [f for f in os.listdir(os.path.join(args.input_path, 'input_surface_data')) if f.startswith('input_surface_') and f.endswith('.npy')]
        if not surface_files:
            raise ValueError(f"No input_surface_*.npy files found in {os.path.join(args.input_path, 'input_surface_data')}")
        
        # 降序排序，保证默认取到最新日期的文件
        surface_files.sort(reverse=True)
        datatime_str = extract_date_from_filename(surface_files[0])
        print(f"No date specified. Detected latest input date: {datatime_str} from file: {surface_files[0]}")
    
    depth_list = [
                    {
                        # suface input file path
                        'input_path': os.path.join(args.input_path, 'input_surface_data','input_surface_{0}.npy'.format(datatime_str)),
                        "output_data":None,
                        'mask_path': os.path.join(file_path, 'mask_surface.npy'),  
                        'layer': '1to22'
                    },
                    {
                        # deep input file path
                        'input_path': os.path.join(args.input_path, 'input_deep_data','input_deep_{0}.npy'.format(datatime_str)),
                        "output_data":None,
                        'mask_path': os.path.join(file_path, 'mask_deep.npy'), 
                        'layer': '23to33'
                    }
                 ]
    yaml_path = os.path.join(file_path, 'data.yaml')

    for depth in depth_list:
        input_path = depth['input_path']
        print(input_path)
        layer = depth['layer']
        # file path of the trained model
        onnx_path = os.path.join(project_path, 'models/xihe_{0}_{1}day.onnx'.format(layer,str(args.lead_day)))
        y = inference_onnx(onnx_path, yaml_path, f'variables_{layer}',f'input_{layer}', f'output_{layer}').inference(input_path)
        mask_file = np.load(depth['mask_path'])
        y[mask_file] = np.nan
        depth['output_data'] = y
    
    # Merge the results of two numpy variables into one numpy variable
    npy_data = np.concatenate([depth_list[0]['output_data'], depth_list[1]['output_data']], axis=1)
    # Convert numpy format into nc file
    npy2nc(npy_data, datatime_str, args.lead_day, args.save_path)