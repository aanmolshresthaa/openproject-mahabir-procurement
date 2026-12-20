Rails.application.routes.draw do
  get "/mahavir_procurement", to: "mahavir_procurement#show"
  get "/mahavir_procurement/inbox", to: "mahavir_procurement#inbox"
  get "/mahavir_procurement/inbox_frame", to: "mahavir_procurement#inbox_frame"
  get "/mahavir_procurement/inbox_context", to: "mahavir_procurement#inbox_context"
  get "/mahavir_procurement/action_items", to: "mahavir_procurement#action_items"
  get "/mahavir_procurement/inbox_count", to: "mahavir_procurement#inbox_count"
  get "/mahavir_procurement/context", to: "mahavir_procurement#context"
  get "/mahavir_procurement/notification_count", to: "mahavir_procurement#notification_count"
  get "/projects/:project_id/procurements", to: "mahavir_procurement#project_index", as: :mahavir_project_procurements
  get "/projects/:project_id/procurements/frame", to: "mahavir_procurement#project_frame"
  get "/projects/:project_id/procurements/context", to: "mahavir_procurement#project_context"
  get "/projects/:project_id/procurements/requests", to: "mahavir_procurement#project_requests"
  match "/mahavir_procurement/api/*path",
        to: "mahavir_procurement#proxy_api",
        via: %i[get post put patch delete]
end
