# frozen_string_literal: true

Rails.application.routes.draw do
  get "projects/:project_id/procurements", to: "open_project/mahabir_procurement/register#show",
      as: :mahabir_procurement_register
  get "mahabir-procurement/projects/:project_id/requests", to: "open_project/mahabir_procurement/register#index",
      constraints: { project_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  scope "mahabir-procurement/requests/:procurement_request_id/attachments",
        constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json } do
    get "", to: "open_project/mahabir_procurement/request_access#attachments"
    post "", to: "open_project/mahabir_procurement/request_access#upload_attachment"
    get ":attachment_id", to: "open_project/mahabir_procurement/request_access#download_attachment",
        constraints: { attachment_id: /[1-9][0-9]{0,18}/ }
    delete ":attachment_id", to: "open_project/mahabir_procurement/request_access#remove_attachment",
           constraints: { attachment_id: /[1-9][0-9]{0,18}/ }
  end

  get "mahabir-procurement/inbox/view", to: "open_project/mahabir_procurement/inbox#show",
      as: :mahabir_procurement_inbox

  get "mahabir-procurement/inbox", to: "open_project/mahabir_procurement/inbox#index",
      defaults: { format: :json }

  get "mahabir-procurement/work-packages/:work_package_id/context",
      to: "open_project/mahabir_procurement/work_package_contexts#show",
      as: :mahabir_procurement_work_package_context,
      constraints: { work_package_id: /[1-9][0-9]*/ },
      defaults: { format: :json }

  get "mahabir-procurement/work-packages/:work_package_id/service-context",
      to: "open_project/mahabir_procurement/work_package_contexts#service_context",
      constraints: { work_package_id: /[1-9][0-9]*/ },
      defaults: { format: :json }

  get "mahabir-procurement/work-packages/:work_package_id/assignment-candidates",
      to: "open_project/mahabir_procurement/work_package_contexts#assignment_candidates",
      constraints: { work_package_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  get "mahabir-procurement/requests/:procurement_request_id/access",
      to: "open_project/mahabir_procurement/request_access#show",
      constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ },
      defaults: { format: :json }

  get "mahabir-procurement/work-packages/:work_package_id/requests",
      to: "open_project/mahabir_procurement/work_package_contexts#index_requests",
      constraints: { work_package_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  post "mahabir-procurement/work-packages/:work_package_id/requests",
       to: "open_project/mahabir_procurement/work_package_contexts#create_request",
       constraints: { work_package_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  get "mahabir-procurement/requests/:procurement_request_id",
      to: "open_project/mahabir_procurement/request_access#detail",
      constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  get "mahabir-procurement/requests/:procurement_request_id/draft",
      to: "open_project/mahabir_procurement/request_access#draft",
      constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  put "mahabir-procurement/requests/:procurement_request_id/draft",
      to: "open_project/mahabir_procurement/request_access#update_draft",
      constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  post "mahabir-procurement/requests/:procurement_request_id/submit",
       to: "open_project/mahabir_procurement/request_access#submit_request",
       constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  get "mahabir-procurement/requests/:procurement_request_id/review",
      to: "open_project/mahabir_procurement/request_access#review",
      constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  post "mahabir-procurement/requests/:procurement_request_id/decision",
       to: "open_project/mahabir_procurement/request_access#decide_request",
       constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  post "mahabir-procurement/requests/:procurement_request_id/handoff",
       to: "open_project/mahabir_procurement/request_access#handoff",
       constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  get "mahabir-procurement/requests/:procurement_request_id/timeline",
      to: "open_project/mahabir_procurement/request_access#timeline",
      constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }

  get "mahabir-procurement/requests/:procurement_request_id/revisions/:revision_number",
      to: "open_project/mahabir_procurement/request_access#revision",
      constraints: { procurement_request_id: /[1-9][0-9]{0,18}/, revision_number: /[1-9][0-9]{0,9}/ },
      defaults: { format: :json }

  post "mahabir-procurement/requests/:procurement_request_id/comments",
       to: "open_project/mahabir_procurement/request_access#add_comment",
       constraints: { procurement_request_id: /[1-9][0-9]{0,18}/ }, defaults: { format: :json }
end
