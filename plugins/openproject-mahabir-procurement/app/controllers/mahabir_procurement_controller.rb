# frozen_string_literal: true

require "net/http"

class MahabirProcurementController < ApplicationController
  before_action :require_login
  before_action :find_project_by_project_id,
                only: %i[project_index project_frame project_context project_requests]
  before_action :ensure_project_procurement_access,
                only: %i[project_index project_frame project_context project_requests]
  menu_item :mahabir_procurement_inbox, only: :inbox
  menu_item :mahabir_project_procurements, only: :project_index
  authorization_checked! :show, :inbox, :inbox_frame, :inbox_context,
                         :action_items, :inbox_count, :context,
                         :notification_count, :proxy_api, :project_index,
                         :project_frame, :project_context, :project_requests
  protect_from_forgery except: :proxy_api

  def show
    query = request.query_parameters.to_h
    work_package = WorkPackage.find_by(id: query["work_package_id"])
    project = work_package&.project || Project.find_by(id: query["project_id"])

    query["project_id"] = project.id.to_s if project
    query["user_id"] = User.current.id.to_s
    query["user_name"] = User.current.name
    query["users"] = project_users(project).to_json

    forward_to_service("/", query: query.to_query)
  end

  def proxy_api
    query = request.query_string.present? ? "?#{request.query_string}" : ""
    api_path = params[:path].to_s
    forward_to_service("/api/#{api_path}#{query}", body: authenticated_body(request.raw_post)) do |upstream|
      deliver_workflow_notification(api_path, upstream)
    end
  end

  def inbox; end

  def inbox_frame
    forward_to_service("/inbox")
  end

  def inbox_context
    render json: {
      actor: { id: User.current.id, name: User.current.name },
      projects: procurement_projects.map { |project| { id: project.id, identifier: project.identifier, name: project.name } }
    }
  end

  def action_items
    forward_to_service("/api/action-items", query: inbox_query(include_waiting: true))
  end

  def inbox_count
    forward_to_service("/api/action-items/count", query: inbox_query)
  end

  def context
    work_package = WorkPackage.find_by(id: params[:work_package_id])
    project = work_package&.project || Project.find_by(id: params[:project_id])

    render json: {
      actor: { id: User.current.id, name: User.current.name },
      users: project_users(project),
      project_id: project&.id,
      work_package_id: work_package&.id,
      subject: work_package&.subject
    }
  end

  def notification_count
    work_package_id = params.require(:work_package_id)
    forward_to_service(
      "/api/action-items/count",
      query: { actor_id: User.current.id, work_package_id: work_package_id }.to_query
    )
  end

  def project_index; end

  def project_frame
    forward_to_service("/project")
  end

  def project_context
    render json: {
      id: @project.id,
      identifier: @project.identifier,
      name: @project.name
    }
  end

  def project_requests
    forward_to_service(
      "/api/project-requests",
      query: { project_id: @project.id }.to_query
    )
  end

  private

  def ensure_project_procurement_access
    deny_access unless @project.visible?(User.current)
  end

  def project_users(project)
    return [{ id: User.current.id, name: User.current.name }] unless project

    project.users
           .where(status: 1)
           .order(:firstname, :lastname, :id)
           .distinct
           .map { |user| { id: user.id, name: user.name } }
  end

  def procurement_projects
    scope = User.current.admin? ? Project.all : User.current.projects
    scope.order(:name, :id).distinct
  end

  def inbox_query(extra = {})
    {
      actor_id: User.current.id,
      project_ids: procurement_projects.unscope(:order).pluck(:id).join(",")
    }.merge(extra).to_query
  end

  def authenticated_body(raw_body)
    return raw_body if raw_body.blank? || !request.media_type&.include?("json")

    payload = JSON.parse(raw_body)
    identity = { "id" => User.current.id, "name" => User.current.name }
    payload["actor"] = identity if payload.key?("actor")
    payload["requester"] = identity if payload.key?("requester")
    payload.to_json
  rescue JSON::ParserError
    raw_body
  end

  def deliver_workflow_notification(api_path, upstream)
    match = api_path.match(%r{\Arequests/\d+/actions/(submit|request_changes|review|reject|send)\z})
    return unless request.post? && upstream.is_a?(Net::HTTPSuccess) && match

    action = match[1]
    snapshot = JSON.parse(upstream.body)
    recipient = notification_recipient(action, snapshot)
    return if recipient.blank?

    MahabirProcurementMailer.workflow_notification(
      recipient: recipient,
      snapshot: snapshot,
      action: action,
      request_url: procurement_request_url(snapshot)
    ).deliver_now
  rescue StandardError => error
    Rails.logger.error(
      "Procurement email delivery failed for #{api_path}: #{error.class}: #{error.message}"
    )
  end

  def notification_recipient(action, snapshot)
    return ENV.fetch("PROCUREMENT_EMAIL_TO") if action == "send"

    user_id = case action
              when "submit" then snapshot["reviewer_id"]
              when "request_changes", "reject" then snapshot["requester_id"]
              when "review" then snapshot["approver_id"]
              end
    User.find_by(id: user_id)&.mail
  end

  def procurement_request_url(snapshot)
    project = Project.find_by(id: snapshot["openproject_project_id"])
    work_package_id = snapshot.fetch("openproject_work_package_id")
    project_identifier = project&.identifier || snapshot["openproject_project_id"]

    "#{Setting.protocol}://#{Setting.host_name}/projects/#{project_identifier}" \
      "/work_packages/#{work_package_id}/procurement?procurement_request_id=#{snapshot.fetch('id')}"
  end

  def forward_to_service(path, query: nil, body: nil)
    base = ENV.fetch("PROCUREMENT_SERVICE_URL", "http://procurement:8090")
    suffix = query.present? ? "?#{query}" : ""
    uri = URI.parse("#{base}#{path}#{suffix}")
    upstream = Net::HTTP.start(uri.host, uri.port, open_timeout: 3, read_timeout: 15) do |http|
      klass = Net::HTTP.const_get(request.request_method.capitalize)
      forwarded = klass.new(uri.request_uri)
      forwarded["Content-Type"] = request.content_type if request.content_type.present?
      forwarded.body = body if body.present?
      http.request(forwarded)
    end

    yield upstream if block_given?

    render plain: upstream.body,
           status: upstream.code.to_i,
           content_type: upstream["Content-Type"] || "application/json"
  rescue StandardError => error
    Rails.logger.error("Procurement service unavailable: #{error.class}: #{error.message}")
    render plain: "Procurement service is temporarily unavailable", status: :bad_gateway
  end
end
