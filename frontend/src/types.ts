export type Kind = 'meals' | 'workouts' | 'study' | 'water' | 'activities'
export type Section = 'Inbox' | 'Knowledge' | 'Overview' | 'Nutrition' | 'Workouts' | 'Activities' | 'AI Assistant' | 'Settings'
export type Totals = {calories:number;protein:number;carbs:number;fat:number;water_ml:number;workout_minutes:number;study_minutes:number;activity_count:number}
export type Exercise = {name:string;sets:number;reps:number;weight_kg:number}
export type Entry = {id:number;occurred_at:string;notes:string;name?:string;portions?:string;calories?:number;protein?:number;carbs?:number;fat?:number;uncertainty_note?:string;photo?:string|null;workout_type?:string;minutes?:number;exercises?:Exercise[];subject?:string;milliliters?:number;category?:string}
export type Dashboard = {whoop_energy_kcal?:number|null;whoop_energy_at?:string|null;whoop_sleep_performance?:number|null;whoop_sleep_at?:string|null;whoop_cycle_strain?:number|null;whoop_cycle_at?:string|null;date:string;today:Totals;week:Totals;month:Totals;goals:Totals;week_start:string;month_start:string;active_days:number;days:(Totals & {date:string})[];timeline:{id:number;kind:Kind;title:string;detail:string;occurred_at:string}[]}
export type Chat = {id:number;role:'user'|'assistant';content:string;occurred_at:string}
