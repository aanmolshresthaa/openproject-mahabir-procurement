Rails.application.routes.draw do
  get "/mahabir_procurement", to: "mahabir_procurement#show"
  get "/mahabir_procurement/inbox", to: "mahabir_procurement#inbox"
  get "/mahabir_procurement/inbox_frame", to: "mahabir_procurement#inbox_frame"
  get "/mahabir_procurement/inbox_context", to: "mahabir_procurement#inbox_context"
  get "/mahabir_procurement/action_items", to: "mahabir_procurement#action_items"
  get "/mahabir_procurement/inbox_count", to: "mahabir_procurement#inbox_count"
  get "/mahabir_procurement/context", to: "mahabir_procurement#context"
  get "/mahabir_procurement/notification_count", to: "mahabir_procurement#notification_count"
  get "/projects/:project_id/procurements", to: "mahabir_procurement#project_index", as: :mahabir_project_procurements
  get "/projects/:project_id/procurements/frame", to: "mahabir_procurement#project_frame"
  get "/projects/:project_id/procurements/context", to: "mahabir_procurement#project_context"
  get "/projects/:project_id/procurements/requests", to: "mahabir_procurement#project_requests"
  match "/mahabir_procurement/api/*path",
        to: "mahabir_procurement#proxy_api",
        via: %i[get post put patch delete]
end
