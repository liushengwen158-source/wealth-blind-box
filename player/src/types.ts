/** 与 docs/api.md 第 9 节完全一致，前端不擅自加字段。 */
export interface RankItem {
  rank: number
  userId: number
  nickname: string
  /** 整数，单位：分 */
  totalAssets: number
  /** 小数，例如 0.12 表示 +12% */
  returnPct: number
  roundReturnPct: number
  trades: number
}

export interface RankingSnapshot {
  items: RankItem[]
  updatedAt: string
}

export interface LoginResult {
  token: string
  user: { id: number; nickname: string; role: string }
}
