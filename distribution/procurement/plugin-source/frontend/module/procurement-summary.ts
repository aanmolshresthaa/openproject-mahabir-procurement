export interface ProcurementSummary {
  id:number;
  title:string|null;
  project_id:number;
  project_name:string;
  description:string;
  status:string;
  work_package_id:number;
  work_package_subject:string;
  work_package_url:string;
  estimated_total:string|null;
  requester:string;
  waiting_on:string|null;
  revision:number;
  item_count:number;
  updated_at:string;
}

export const statusLabels:Record<string, string> = {
  draft: 'Draft',
  changes_requested: 'Changes requested',
  in_review: 'In review',
  reviewed: 'Awaiting final approval',
  approved: 'Approved',
  rejected: 'Rejected',
  sent: 'Sent to procurement',
};
