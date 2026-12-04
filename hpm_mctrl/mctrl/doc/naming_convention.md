# 项目命名规范

## 1. 目的

本文档用于统一本项目中的变量、函数、类型、宏、枚举、文件名的命名风格，以提升：

- 可读性
- 可维护性
- 一致性
- 协作效率

命名原则：

- 风格统一
- 语义清晰
- 物理意义明确
- 必要时体现单位和状态
- 避免无意义缩写

---

## 2. 总体规则

| 对象 | 命名风格 | 示例 |
|---|---|---|
| 变量 | `PascalCase` | `SpeedRpm`, `ElectricalAngle` |
| 函数 | `PascalCase` | `CalculateRpm`, `GetBusVoltage` |
| 宏 | `UPPER_SNAKE_CASE` | `PWM_FREQ`, `MAX_UREF` |
| 结构体类型 | `PascalCase_t` | `MotorCtrl_t`, `MotorVoltage_t` |
| 枚举类型 | `PascalCase_t` | `MotorDirection_t`, `MotorRunState_t` |
| 枚举值 | `UPPER_SNAKE_CASE` | `MOTOR_DIR_CW`, `MOTOR_STATE_ALIGN` |
| 文件名 | `lower_snake_case` | `pid_regulators.h`, `motor_control.c` |

---

## 3. 变量命名规范

### 3.1 基本规则

变量统一使用 `PascalCase`。

示例：

```c
SpeedRpm
SpeedRpmFilt
ElectricalAngle
BusVoltageAdc
VoltagePu
```

### 3.2 布尔变量

布尔变量或状态标志应尽量体现状态含义，避免使用模糊命名。

推荐：

```c
MotorRunEnable
ChangeToSpeedCloseLoopFlag
IsAligned
HasFault
```

不推荐：

```c
Flag
TempFlag
StateFlag
```

### 3.3 全局变量

全局变量可以直接使用 `PascalCase`，只要整个项目保持一致即可。

示例：

```c
MotorCtrl
Triangle
BufferFlt
```

如果后续希望进一步区分全局变量，可以统一使用一种前缀风格，例如 `g_`，但不要混用两套规则。

---

## 4. 函数命名规范

函数统一使用 `PascalCase`。

建议采用：

- 动词 + 名词
- 体现行为和对象
- 避免临时性、模糊性命名

示例：

```c
GetBusVoltage
CalculateRpm
CalculateMotorTorque
VoltageFeedforwardCompensate
MotorControlCoeffInit
```

推荐动词前缀：

- `Get`
- `Set`
- `Init`
- `Calculate`
- `Update`
- `Compensate`
- `Check`
- `Handle`

不推荐：

```c
DoIt
Test1
TmpFunc
Run2
```

---

## 5. 类型命名规范

### 5.1 结构体类型

结构体类型使用 `PascalCase_t`。

示例：

```c
MotorCtrl_t
MotorCurrent_t
MotorVoltage_t
MotorAngle_t
```

### 5.2 枚举类型

枚举类型同样使用 `PascalCase_t`。

示例：

```c
MotorDirection_t
MotorRunState_t
ObserveType_t
```

### 5.3 新代码避免继续沿用旧前缀风格

不建议在新代码中继续使用：

```c
stc_motor_ctrol_t
enu_motordirection_t
```

建议改为：

```c
MotorCtrl_t
MotorDirection_t
```

---

## 6. 枚举值命名规范

枚举值统一使用 `UPPER_SNAKE_CASE`，并建议带类别前缀，避免命名冲突。

示例：

```c
typedef enum
{
    MOTOR_DIR_CCW = 0,
    MOTOR_DIR_CW = 1,
} MotorDirection_t;
```

```c
typedef enum
{
    MOTOR_STATE_SELF_TEST = 0,
    MOTOR_STATE_IPD = 1,
    MOTOR_STATE_NORMAL_RUNNING = 2,
} MotorRunState_t;
```

不推荐直接使用过短的枚举值：

```c
CCW
CW
ALIGN
FAULT
```

因为项目变大后容易发生命名冲突。

---

## 7. 宏命名规范

宏统一使用 `UPPER_SNAKE_CASE`。

示例：

```c
PWM_FREQ
MAX_UREF
SPEED_LOOP_TS
MOTOR_TORQUE_CONSTANT
```

宏名应尽量体现用途。

示例：

```c
PID_SPEED_UPPER_LIMIT_OUTPUT
ENCODER_MAX_COUNT
OPEN_LOOP_OUTPUT_START
```

---

## 8. 文件命名规范

文件名统一使用 `lower_snake_case`。

示例：

```text
pmsm.h
pmsm.c
pid_regulators.h
pid_regulators.c
motor_control.c
encoder_utils.h
```

不推荐：

```text
Pmsm.c
PIDRegulators.h
motorControl.c
```

---

## 9. 缩写使用规范

### 9.1 可保留的常见缩写

以下缩写在项目中可以保留，但要保持一致：

- `Adc`
- `Pwm`
- `Rpm`
- `Pid`
- `Bemf`
- `Flux`
- `Theta`
- `Omega`
- `Iq`
- `Id`
- `Valpha`
- `Vbeta`

### 9.2 不推荐的模糊缩写

不推荐：

- `Cof`
- `Tmp`
- `Flg`
- `Offest`

建议改为：

- `Coeff`
- `Temp`
- `Flag`
- `Offset`

---

## 10. 物理量命名规范

控制系统变量应尽量体现：

- 物理意义
- 单位
- 状态
- 定点格式

### 10.1 单位建议写入名称

示例：

```c
SpeedRpm
OmegaElec
TorqueNm
BusVoltageAdc
```

### 10.2 状态建议写入名称

示例：

```c
SpeedRpmFilt
ObserveOmega
VoltagePu
CurrentPuQ14
```

### 10.3 常用推荐后缀

- `Adc`：ADC 原始值
- `Pu`：标幺值
- `Q14`、`Q12`：定点格式
- `Filt`：滤波值
- `Ref`：参考值
- `Cmd`：命令值
- `Offset`：偏移量
- `Coeff`：系数

示例：

```c
SpeedRefRpm
IqRefQ14
VoltagePu
OmegaPuQ14
EncoderOffset
FluxCoeff
```

---

## 11. 拼写规范

所有命名必须保证拼写正确。

常见错误示例：

- `Offest` -> `Offset`
- `Ctrol` -> `Ctrl` 或 `Control`
- `Drig` -> `Drive`
- `Cof` -> `Coeff`

---

## 12. 避免无意义命名

以下类型的命名应尽量避免：

```c
cof1
cof2
temp1
temp2
value
output1
flag
runState2
```

应改为能体现真实用途的名称。

示例：

```c
FluxPmCoeff
LdCurrentCoeff
VoltageCompensationCoeff
SpeedLoopOutput
EncoderZeroOffset
```

---

## 13. 示例

### 推荐

```c
SpeedRpm
SpeedRpmFilt
ElectricalAngle
MechanicalAngle
EncoderRawValue
EncoderZeroOffset
CalculateMotorTorque
VoltageFeedforwardCompensate
MotorDirection_t
MOTOR_DIR_CW
```

### 不推荐

```c
cof1
tmp1
flag
doit
stc_motor_ctrol_t
```

---

## 14. 迁移策略

不建议一次性对整个项目做大规模全量重命名，推荐以下渐进式策略：

1. 新增代码必须遵守本规范
2. 修改旧模块时，顺手统一该模块中的命名
3. 优先修复拼写错误
4. 优先整理高频核心变量，再处理低影响内部变量
5. 避免在同一个文件中混用多种风格

---

## 15. 当前项目推荐风格总结

当前项目建议统一采用：

- 变量：`PascalCase`
- 函数：`PascalCase`
- 宏：`UPPER_SNAKE_CASE`
- 枚举类型：`PascalCase_t`
- 枚举值：`UPPER_SNAKE_CASE`
- 文件名：`lower_snake_case`

后续新增代码和重构代码都应以此作为默认标准。
